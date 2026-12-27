"""ETL 主流程：原始 CSV → 流式清洗 → SQLite 事实/隔离/集市 → 文件导出与运行证据。"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .analytics import export_tables
from .cleaning import CleanedVisit, CleanOutcome, VisitCleaner
from .constants import (
    GENERATOR_VERSION,
    OBS_END,
    OBS_START,
    RAW_HEADER,
    REJECT_LABELS,
    REJECT_ORDER,
    VISIT_STATUSES,
)

BATCH_SIZE = 10_000

SCHEMA_SQL = """
CREATE TABLE etl_run (
    run_id INTEGER PRIMARY KEY CHECK (run_id = 1),
    pipeline_version TEXT NOT NULL,
    generator_version TEXT NOT NULL,
    seed INTEGER,
    input_file TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    input_bytes INTEGER NOT NULL,
    raw_rows INTEGER NOT NULL,
    clean_rows INTEGER NOT NULL,
    rejected_rows INTEGER NOT NULL,
    completed_rows INTEGER NOT NULL,
    excluded_non_completed_rows INTEGER NOT NULL,
    departments_in_data INTEGER NOT NULL,
    observation_start TEXT NOT NULL,
    observation_end TEXT NOT NULL,
    dept_normalized_rows INTEGER NOT NULL,
    age_missing_rows INTEGER NOT NULL,
    age_invalid_rows INTEGER NOT NULL,
    age_imputed_rows INTEGER NOT NULL,
    gender_missing_rows INTEGER NOT NULL,
    gender_invalid_rows INTEGER NOT NULL,
    gender_imputed_rows INTEGER NOT NULL,
    insurance_missing_rows INTEGER NOT NULL,
    insurance_invalid_rows INTEGER NOT NULL,
    insurance_imputed_rows INTEGER NOT NULL,
    diagnosis_fallback_rows INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    elapsed_seconds REAL NOT NULL
);

CREATE TABLE fact_visit (
    visit_id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL,
    department TEXT NOT NULL,
    visit_date TEXT NOT NULL,
    visit_time TEXT NOT NULL,
    visit_type TEXT NOT NULL,
    status TEXT NOT NULL,
    age INTEGER,
    age_group TEXT NOT NULL,
    gender TEXT NOT NULL,
    insurance_type TEXT NOT NULL,
    diagnosis_code TEXT NOT NULL,
    fee_cents INTEGER NOT NULL CHECK (fee_cents >= 0),
    source_row INTEGER NOT NULL UNIQUE,
    is_completed INTEGER NOT NULL CHECK (is_completed IN (0, 1))
);

CREATE TABLE quarantine_visit (
    source_row INTEGER PRIMARY KEY,
    visit_id_raw TEXT,
    reject_code TEXT NOT NULL,
    reject_detail TEXT NOT NULL,
    raw_record TEXT NOT NULL
);
"""

FACT_INSERT = """
INSERT INTO fact_visit (
    visit_id, patient_id, department, visit_date, visit_time, visit_type, status,
    age, age_group, gender, insurance_type, diagnosis_code, fee_cents, source_row, is_completed
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

QUARANTINE_INSERT = """
INSERT INTO quarantine_visit (source_row, visit_id_raw, reject_code, reject_detail, raw_record)
VALUES (?, ?, ?, ?, ?)
"""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _insert_run(conn: sqlite3.Connection, values: dict[str, Any]) -> None:
    columns = ", ".join(values.keys())
    placeholders = ", ".join(":" + key for key in values)
    conn.execute(f"INSERT INTO etl_run ({columns}) VALUES ({placeholders})", values)


def run_pipeline(
    input_path: str | os.PathLike[str] = "data/raw/visits_raw.csv",
    db_path: str | os.PathLike[str] = "build/medflow.sqlite3",
    artifacts_dir: str | os.PathLike[str] = "artifacts",
    batch_size: int = BATCH_SIZE,
    echo: bool = True,
) -> dict[str, Any]:
    """执行一次完整的幂等重建；返回并落盘运行指标。"""

    input_path = Path(input_path)
    db_path = Path(db_path)
    artifacts_dir = Path(artifacts_dir)
    if not input_path.is_file():
        raise FileNotFoundError(f"找不到输入文件: {input_path}")

    tables_dir = artifacts_dir / "tables"
    evidence_dir = artifacts_dir / "evidence"
    tables_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    building_path = db_path.with_name(db_path.name + ".building")
    if building_path.exists():
        building_path.unlink()

    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    t0 = time.perf_counter()
    input_bytes = input_path.stat().st_size
    input_sha = file_sha256(input_path)
    meta_path = input_path.with_suffix(".meta.json")
    meta: dict[str, Any] = {}
    meta_sha_matches: bool | None = None
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta_sha_matches = meta.get("sha256") == input_sha
        except (json.JSONDecodeError, OSError):
            meta = {}

    conn = sqlite3.connect(building_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "PRAGMA journal_mode = MEMORY;"
        "PRAGMA synchronous = OFF;"
        "PRAGMA temp_store = MEMORY;"
        "PRAGMA cache_size = -131072;"
        "PRAGMA locking_mode = EXCLUSIVE;"
    )
    conn.executescript(SCHEMA_SQL)

    cleaner = VisitCleaner()
    reject_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    soft: Counter[str] = Counter()
    raw_rows = clean_rows = completed_rows = 0
    fact_batch: list[CleanedVisit] = []
    quarantine_batch: list[tuple[int, str, str, str, str]] = []

    def flush() -> None:
        if fact_batch:
            conn.executemany(FACT_INSERT, fact_batch)
            fact_batch.clear()
        if quarantine_batch:
            conn.executemany(QUARANTINE_INSERT, quarantine_batch)
            quarantine_batch.clear()

    with open(input_path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration as exc:
            raise ValueError("输入 CSV 为空文件") from exc
        if header != list(RAW_HEADER):
            raise ValueError(f"输入表头不符合 {GENERATOR_VERSION} 约定: {header!r}")
        for source_row, raw in enumerate(reader, start=2):
            raw_rows += 1
            outcome: CleanOutcome = cleaner.clean(raw, source_row)
            record = outcome.record
            if record is not None:
                clean_rows += 1
                status_counts[record.status] += 1
                if record.is_completed:
                    completed_rows += 1
                fact_batch.append(record)
                if outcome.dept_normalized:
                    soft["dept_normalized_rows"] += 1
                if outcome.age_missing:
                    soft["age_missing_rows"] += 1
                if outcome.age_invalid:
                    soft["age_invalid_rows"] += 1
                if outcome.gender_missing:
                    soft["gender_missing_rows"] += 1
                if outcome.gender_invalid:
                    soft["gender_invalid_rows"] += 1
                if outcome.insurance_missing:
                    soft["insurance_missing_rows"] += 1
                if outcome.insurance_invalid:
                    soft["insurance_invalid_rows"] += 1
                if outcome.diagnosis_fallback:
                    soft["diagnosis_fallback_rows"] += 1
            else:
                code = outcome.reject_code or "E01"
                reject_counts[code] += 1
                raw_json = json.dumps(raw, ensure_ascii=False, separators=(",", ":"))
                visit_id_raw = raw[0][:80] if raw else ""
                quarantine_batch.append((source_row, visit_id_raw, code, outcome.reject_detail, raw_json))
            if len(fact_batch) >= batch_size or len(quarantine_batch) >= batch_size:
                flush()
    flush()
    conn.commit()
    t_extract = time.perf_counter() - t0

    rejected_rows = sum(reject_counts.values())
    excluded_non_completed = clean_rows - completed_rows
    if raw_rows != clean_rows + rejected_rows:
        raise RuntimeError("对账失败：raw_rows != clean_rows + rejected_rows")
    if clean_rows != completed_rows + excluded_non_completed:
        raise RuntimeError("对账失败：clean_rows != completed_rows + excluded_non_completed")
    if raw_rows == 0:
        raise ValueError("输入 CSV 没有数据行")

    # 索引与集市在批量写入完成后一次性构建。
    conn.executescript(
        """
        CREATE INDEX idx_fact_dept_completed ON fact_visit(department, is_completed);
        CREATE INDEX idx_fact_date_completed ON fact_visit(visit_date, is_completed);
        CREATE INDEX idx_quarantine_code ON quarantine_visit(reject_code);
        """
    )
    marts_sql = (Path(__file__).with_name("sql") / "marts.sql").read_text(encoding="utf-8")
    conn.executescript(marts_sql)
    conn.commit()
    t_marts = time.perf_counter() - t0 - t_extract

    departments = conn.execute(
        "SELECT COUNT(DISTINCT department) AS n FROM fact_visit WHERE is_completed = 1"
    ).fetchone()["n"]
    total_visits = conn.execute(
        "SELECT COUNT(*) AS n FROM fact_visit WHERE is_completed = 1"
    ).fetchone()["n"]
    if total_visits != completed_rows:
        raise RuntimeError("对账失败：集市就诊量合计与已完成事实行数不一致")

    soft_quality = {
        "dept_normalized_rows": soft["dept_normalized_rows"],
        "age_missing_rows": soft["age_missing_rows"],
        "age_invalid_rows": soft["age_invalid_rows"],
        "age_imputed_rows": soft["age_missing_rows"] + soft["age_invalid_rows"],
        "gender_missing_rows": soft["gender_missing_rows"],
        "gender_invalid_rows": soft["gender_invalid_rows"],
        "gender_imputed_rows": soft["gender_missing_rows"] + soft["gender_invalid_rows"],
        "insurance_missing_rows": soft["insurance_missing_rows"],
        "insurance_invalid_rows": soft["insurance_invalid_rows"],
        "insurance_imputed_rows": soft["insurance_missing_rows"] + soft["insurance_invalid_rows"],
        "diagnosis_fallback_rows": soft["diagnosis_fallback_rows"],
    }

    def pct(numerator: int, denominator: int) -> float:
        return round(numerator * 100.0 / denominator, 4) if denominator else 0.0

    quality: dict[str, Any] = {
        "raw_rows": raw_rows,
        "rejected_rows": rejected_rows,
        "clean_rows": clean_rows,
        "completed_rows": completed_rows,
        "excluded_non_completed_rows": excluded_non_completed,
        "departments_in_data": departments,
        "reject_rate_pct": pct(rejected_rows, raw_rows),
        "clean_pass_rate_pct": pct(clean_rows, raw_rows),
        "completion_rate_of_clean_pct": pct(completed_rows, clean_rows),
        "completed_retention_of_raw_pct": pct(completed_rows, raw_rows),
        "rejections": [
            {
                "code": code,
                "label": REJECT_LABELS[code],
                "count": reject_counts.get(code, 0),
                "share_of_raw_pct": pct(reject_counts.get(code, 0), raw_rows),
            }
            for code in REJECT_ORDER
        ],
        "soft_quality": soft_quality,
        "clean_status_counts": {status: status_counts.get(status, 0) for status in VISIT_STATUSES},
        "invariants": {
            "raw_eq_clean_plus_rejected": raw_rows == clean_rows + rejected_rows,
            "clean_eq_completed_plus_excluded": clean_rows == completed_rows + excluded_non_completed,
            "sum_rejections_eq_rejected": sum(reject_counts.values()) == rejected_rows,
            "mart_total_eq_completed": total_visits == completed_rows,
        },
    }

    t_meta = time.perf_counter() - t0
    _insert_run(
        conn,
        {
            "run_id": 1,
            "pipeline_version": __version__,
            "generator_version": str(meta.get("generator", "external-csv")),
            "seed": meta.get("seed"),
            "input_file": input_path.name,
            "input_sha256": input_sha,
            "input_bytes": input_bytes,
            "raw_rows": raw_rows,
            "clean_rows": clean_rows,
            "rejected_rows": rejected_rows,
            "completed_rows": completed_rows,
            "excluded_non_completed_rows": excluded_non_completed,
            "departments_in_data": departments,
            "observation_start": OBS_START.isoformat(),
            "observation_end": OBS_END.isoformat(),
            "dept_normalized_rows": soft_quality["dept_normalized_rows"],
            "age_missing_rows": soft_quality["age_missing_rows"],
            "age_invalid_rows": soft_quality["age_invalid_rows"],
            "age_imputed_rows": soft_quality["age_imputed_rows"],
            "gender_missing_rows": soft_quality["gender_missing_rows"],
            "gender_invalid_rows": soft_quality["gender_invalid_rows"],
            "gender_imputed_rows": soft_quality["gender_imputed_rows"],
            "insurance_missing_rows": soft_quality["insurance_missing_rows"],
            "insurance_invalid_rows": soft_quality["insurance_invalid_rows"],
            "insurance_imputed_rows": soft_quality["insurance_imputed_rows"],
            "diagnosis_fallback_rows": soft_quality["diagnosis_fallback_rows"],
            "started_at": started_at,
            "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "elapsed_seconds": round(t_meta, 4),
        },
    )
    conn.commit()

    t_export_start = time.perf_counter()
    exported = export_tables(conn, tables_dir)
    t_export = time.perf_counter() - t_export_start
    table_counts = {}
    for table in (
        "fact_visit", "quarantine_visit", "etl_run", "mart_department_visits", "mart_monthly_visits",
        "mart_monthly_department", "mart_daily_visits", "mart_hourly_visits", "mart_age_groups",
        "mart_gender_visits", "mart_insurance_visits", "mart_kpis", "etl_reject_stats",
    ):
        table_counts[table] = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
    conn.close()
    os.replace(building_path, db_path)
    db_size = db_path.stat().st_size

    finished_at = datetime.now().astimezone().isoformat(timespec="seconds")
    total_seconds = time.perf_counter() - t0
    metrics: dict[str, Any] = {
        "pipeline_version": __version__,
        "generator_version": str(meta.get("generator") or "external-csv"),
        "run_started_at": started_at,
        "run_finished_at": finished_at,
        "environment": {
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
        },
        "input": {
            "file": input_path.name,
            "bytes": input_bytes,
            "sha256": input_sha,
            "rows": raw_rows,
            "generator": meta.get("generator"),
            "seed": meta.get("seed"),
            "metadata_sha_matches": meta_sha_matches,
        },
        "warehouse": {
            "file": db_path.name,
            "bytes": db_size,
            "table_row_counts": table_counts,
        },
        "phases_seconds": {
            "extract_clean_load": round(t_extract, 4),
            "indexes_and_marts": round(t_marts, 4),
            "insert_run_ledger": round(t_meta - t_extract - t_marts, 4),
            "export_csv": round(t_export, 4),
            "total_to_commit": round(total_seconds, 4),
        },
        "throughput": {
            "raw_rows_per_second_total": round(raw_rows / total_seconds, 1),
            "clean_rows_per_second_etl": round(clean_rows / t_extract, 1),
            "raw_mb_per_second_total": round((input_bytes / 1_000_000) / total_seconds, 2),
        },
        "exported_csv_rows": exported,
        "data_quality": quality,
    }
    (evidence_dir / "run_metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (evidence_dir / "data_quality.json").write_text(json.dumps(quality, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if echo:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        print(f"[ETL] 原始记录 {raw_rows:,} | 技术拒绝 {rejected_rows:,} ({quality['reject_rate_pct']:.2f}%) | 有效 {clean_rows:,}")
        print(f"[ETL] 已完成就诊 {completed_rows:,} | 业务排除(取消/退号/未到诊) {excluded_non_completed:,} | 科室 {departments}")
        print(f"[ETL] 总耗时 {total_seconds:.3f}s | 原始吞吐 {raw_rows / total_seconds:,.0f} 行/s | 数仓 {db_size / 1_000_000:.2f} MB")
    return metrics
