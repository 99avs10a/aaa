"""DR-01 引擎对比实验：SQLite 流式管线 vs pandas 内存向量化原型。

用法：
    python experiments/benchmark_engines.py --input data/raw/visits_raw.csv \
        --out artifacts/evidence/benchmark_engines.json

两个 worker 均在独立子进程中执行，互不复用内存；peak_working_set_mb 取自操作系统进程计数
（包含解释器与已导入依赖），method_seconds 只统计核心读取/处理/聚合耗时。
pandas 路径仅用于架构对比原型，不属于生产运行时依赖。
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def peak_working_set_mb() -> float:
    if os.name == "nt":
        class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t),
            ]

        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX), wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS_EX)
        handle = kernel32.GetCurrentProcess()
        ok = psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
        if not ok:
            raise OSError("GetProcessMemoryInfo failed")
        return round(counters.PeakWorkingSetSize / (1024 * 1024), 2)
    import resource

    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def worker_sqlite(input_path: Path, work: Path, result_path: Path) -> dict:
    from medflow import __version__
    from medflow.pipeline import run_pipeline

    db = work / "sqlite_engine" / "warehouse.sqlite3"
    artifacts = work / "sqlite_engine" / "artifacts"
    t0 = time.perf_counter()
    metrics = run_pipeline(input_path, db, artifacts, echo=False)
    elapsed = time.perf_counter() - t0
    q = metrics["data_quality"]
    conn = sqlite3.connect(db)
    dept = {r[0]: r[1] for r in conn.execute("SELECT department, visits FROM mart_department_visits")}
    conn.close()
    peak = peak_working_set_mb()
    result = {
        "engine": "sqlite_stream",
        "runtime": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "third_party_runtime_dependencies": [],
        },
        "scope": "读取脏 CSV → 逐行硬/软规则清洗与去重 → SQLite 持久化 fact/quarantine/marts → UTF-8 CSV 导出",
        "raw_rows": q["raw_rows"],
        "clean_rows": q["clean_rows"],
        "rejected_rows": q["rejected_rows"],
        "completed_rows": q["completed_rows"],
        "excluded_rows": q["excluded_non_completed_rows"],
        "dept_visits": dict(sorted(dept.items())),
        "reject_counts": {r["code"]: r["count"] for r in q["rejections"] if r["count"]},
        "status_counts": q["clean_status_counts"],
        "method_seconds": round(elapsed, 4),
        "peak_working_set_mb": peak,
        "warehouse_bytes": db.stat().st_size,
        "pipeline_version": __version__,
        "phase_seconds": metrics["phases_seconds"],
    }
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def pandas_vectorized_prototype(input_path: Path) -> dict:
    """独立编写的 pandas 向量化原型：与生产清洗规则同口径，用于对比而非生产执行。"""

    import numpy as np
    import pandas as pd

    from medflow.constants import (
        DEPARTMENT_ALIASES,
        DEPARTMENT_PROFILES,
        GENDERS,
        INSURANCE_TYPES,
        VISIT_STATUSES,
        VISIT_TYPES,
    )

    depts = list(DEPARTMENT_PROFILES.keys())
    t0 = time.perf_counter()
    df = pd.read_csv(input_path, dtype=str, keep_default_na=False, na_filter=False, encoding="utf-8-sig")
    raw_rows = int(len(df))
    codes = pd.Series("", index=df.index, dtype="object")
    pending = pd.Series(True, index=df.index)

    # E01 必填字段缺失
    required_cols = ["visit_id", "patient_id", "department", "visit_date", "visit_time", "visit_type", "status", "fee"]
    required_ok = pd.Series(True, index=df.index)
    for col in required_cols:
        required_ok &= df[col].str.strip().ne("")
    bad = pending & ~required_ok
    codes.loc[bad] = "E01"
    pending &= required_ok

    # E02 科室映射
    compact_dept = df["department"].str.replace(r"\s+", "", regex=True)
    dept_norm = compact_dept.replace(DEPARTMENT_ALIASES)
    dept_ok = dept_norm.isin(depts)
    bad = pending & ~dept_ok
    codes.loc[bad] = "E02"
    pending &= dept_ok

    # E03 日期
    date_text = df["visit_date"].str.strip()
    parsed_date = pd.to_datetime(date_text, format="%Y-%m-%d", errors="coerce")
    date_ok = (
        date_text.str.fullmatch(r"\d{4}-\d{2}-\d{2}").fillna(False)
        & parsed_date.ge(pd.Timestamp("2025-01-01"))
        & parsed_date.le(pd.Timestamp("2025-12-31"))
    )
    bad = pending & ~date_ok
    codes.loc[bad] = "E03"
    pending &= date_ok

    # E04 时间
    time_text = df["visit_time"].str.strip()
    time_parts = time_text.str.extract(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")
    hour = pd.to_numeric(time_parts[0], errors="coerce")
    minute = pd.to_numeric(time_parts[1], errors="coerce")
    second = pd.to_numeric(time_parts[2], errors="coerce").fillna(0.0)
    time_ok = hour.notna() & hour.le(23) & minute.le(59) & second.le(59)
    bad = pending & ~time_ok
    codes.loc[bad] = "E04"
    pending &= time_ok

    # E05 枚举
    visit_type_norm = df["visit_type"].str.strip()
    status_norm = df["status"].str.strip()
    enum_ok = visit_type_norm.isin(list(VISIT_TYPES)) & status_norm.isin(list(VISIT_STATUSES))
    bad = pending & ~enum_ok
    codes.loc[bad] = "E05"
    pending &= enum_ok

    # E06 费用
    fee_numeric = pd.to_numeric(df["fee"].str.strip(), errors="coerce")
    fee_array = fee_numeric.to_numpy(dtype="float64", na_value=np.nan)
    fee_ok = pd.Series(
        np.isfinite(fee_array) & (np.nan_to_num(fee_array, nan=-1.0) >= 0) & (fee_array <= 100000),
        index=df.index,
    )
    bad = pending & ~fee_ok
    codes.loc[bad] = "E06"
    pending &= fee_ok

    # E07 重复就诊号：仅在通过硬规则的记录中保留最早一条
    visit_id_norm = df["visit_id"].str.strip().str.upper()
    duplicate = pending & visit_id_norm.duplicated(keep="first")
    codes.loc[duplicate] = "E07"
    clean_mask = pending & ~duplicate
    completed_mask = clean_mask & status_norm.eq("已完成")

    dept_values = dept_norm[completed_mask]
    dept_counts = {str(k): int(v) for k, v in dept_values.value_counts().items()}
    reject_counts = {str(k): int(v) for k, v in codes[codes.ne("")].value_counts().sort_index().items()}
    status_counts = {str(k): int(v) for k, v in status_norm[clean_mask].value_counts().items()}
    clean_rows = int(clean_mask.sum())
    completed_rows = int(completed_mask.sum())
    elapsed = time.perf_counter() - t0
    result = {
        "engine": "pandas_memory",
        "runtime": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__},
        "scope": "读取脏 CSV → pandas 向量化规则清洗与去重 → 内存分组得到相同科室完成量（原型，不落数仓、不导出、不做性别/医保等衍生集市）",
        "raw_rows": raw_rows,
        "clean_rows": clean_rows,
        "rejected_rows": raw_rows - clean_rows,
        "completed_rows": completed_rows,
        "excluded_rows": clean_rows - completed_rows,
        "dept_visits": dict(sorted(dept_counts.items())),
        "reject_counts": dict(sorted(reject_counts.items())),
        "status_counts": status_counts,
        "method_seconds": round(elapsed, 4),
        "peak_working_set_mb": peak_working_set_mb(),
    }
    return result


def worker_pandas(input_path: Path, work: Path, result_path: Path) -> dict:
    import pandas as pd
    import numpy as np

    import_start = time.perf_counter()
    # 模块已在函数入口导入，这里仅记录导入后的峰值基线。
    result = pandas_vectorized_prototype(input_path)
    result["import_seconds_before_method"] = 0.0
    result["pandas_dtype_backend_note"] = f"pandas {pd.__version__} / numpy {np.__version__}；未启用可选 pyarrow 后端"
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def run_suite(input_path: Path, work: Path, out_path: Path) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict] = {}
    for engine in ("sqlite", "pandas"):
        result_path = work / f"result_{engine}.json"
        if result_path.exists():
            result_path.unlink()
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", engine, "--input", str(input_path), "--work", str(work), "--out", str(result_path)]
        print(f"[benchmark] 运行 {engine} worker ...", flush=True)
        completed = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        if completed.returncode != 0:
            print(completed.stdout)
            print(completed.stderr)
            raise RuntimeError(f"{engine} worker 失败，exit={completed.returncode}")
        results[engine] = json.loads(result_path.read_text(encoding="utf-8"))
        print(f"[benchmark] {engine}: {results[engine]['method_seconds']} s, peak {results[engine]['peak_working_set_mb']} MB", flush=True)

    sqlite_result = results["sqlite"]
    pandas_result = results["pandas"]
    numeric_fields = ("raw_rows", "clean_rows", "rejected_rows", "completed_rows", "excluded_rows")
    consistency = {field: sqlite_result[field] == pandas_result[field] for field in numeric_fields}
    consistency["reject_counts_equal"] = sqlite_result["reject_counts"] == pandas_result["reject_counts"]
    consistency["dept_visits_equal"] = sqlite_result["dept_visits"] == pandas_result["dept_visits"]
    consistency["status_counts_equal"] = sqlite_result["status_counts"] == pandas_result["status_counts"]
    report = {
        "experiment": "DR-01: SQLite 流式管线 vs pandas 内存向量化原型",
        "input": {
            "file": input_path.name,
            "rows": sqlite_result["raw_rows"],
            "bytes": input_path.stat().st_size,
            "sha256": file_sha256(input_path),
        },
        "engines": results,
        "consistency": consistency,
        "all_results_identical": all(consistency.values()),
        "sqlite_speed_vs_pandas": round(pandas_result["method_seconds"] / sqlite_result["method_seconds"], 3),
        "pandas_peak_memory_vs_sqlite": round(pandas_result["peak_working_set_mb"] / sqlite_result["peak_working_set_mb"], 3),
        "notes": [
            "sqlite_stream 计时与内存包含生产级全流程（含落盘、索引、9 个集市/账本与 CSV 导出）；pandas_memory 仅为同口径读取/清洗/聚合原型，范围更窄。",
            "因此耗时差不能简单解释为引擎本身快慢；结论需同时考虑依赖、可审计性、输出范围与峰值内存。",
            "peak_working_set_mb 为操作系统报告的进程峰值工作集，包含解释器及已导入库。",
        ],
    }
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MedFlow DR-01 引擎对比基准")
    parser.add_argument("--input", default=str(ROOT / "data" / "raw" / "visits_raw.csv"))
    parser.add_argument("--out", default=str(ROOT / "artifacts" / "evidence" / "benchmark_engines.json"))
    parser.add_argument("--work", default=str(ROOT / "build" / "bench" / "engines"))
    parser.add_argument("--worker", choices=["sqlite", "pandas"], help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    input_path, out_path, work = Path(args.input), Path(args.out), Path(args.work)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if args.worker == "sqlite":
        worker_sqlite(input_path, work, out_path)
        return 0
    if args.worker == "pandas":
        worker_pandas(input_path, work, out_path)
        return 0
    report = run_suite(input_path, work, out_path)
    print(json.dumps({"all_results_identical": report["all_results_identical"], "consistency": report["consistency"]}, ensure_ascii=False))
    print(f"[benchmark] 已写入 {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
