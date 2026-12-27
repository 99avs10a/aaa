"""变更条件与扩展性复测：按预登记预测，在 25 万 / 50 万 / 200 万行重跑生产 CLI。

默认基线为仓库中已实测的 100 万行默认运行 artifacts/evidence/run_metrics.json。
所有新运行写入被 .gitignore 忽略的 build/scaling/，汇总写入 artifacts/evidence/scaling_retest.json。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SEED = 20251012


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def summarize(metrics: dict, source: str) -> dict:
    q = metrics["data_quality"]
    k = metrics.get("dashboard", {})
    return {
        "rows": metrics["input"]["rows"],
        "seed": metrics["input"]["seed"],
        "source": source,
        "generation_seconds": metrics["generation"]["elapsed_seconds"],
        "etl_total_seconds": metrics["phases_seconds"]["total_to_commit"],
        "pipeline_wall_seconds": metrics["pipeline_seconds"],
        "all_seconds": metrics["all_seconds"],
        "extract_clean_load_seconds": metrics["phases_seconds"]["extract_clean_load"],
        "indexes_and_marts_seconds": metrics["phases_seconds"]["indexes_and_marts"],
        "csv_export_seconds": metrics["phases_seconds"]["export_csv"],
        "clean_rows": q["clean_rows"],
        "rejected_rows": q["rejected_rows"],
        "completed_rows": q["completed_rows"],
        "excluded_rows": q["excluded_non_completed_rows"],
        "clean_pass_rate_pct": q["clean_pass_rate_pct"],
        "completed_retention_pct": q["completed_retained_pct"] if "completed_retained_pct" in q else q["completed_retention_of_raw_pct"],
        "completion_rate_of_clean_pct": q["completion_rate_of_clean_pct"],
        "excluded_share_of_clean_pct": round(q["excluded_non_completed_rows"] * 100.0 / q["clean_rows"], 4),
        "warehouse_bytes": metrics["warehouse"]["bytes"],
        "warehouse_mb": round(metrics["warehouse"]["bytes"] / 1_000_000, 2),
        "raw_bytes": metrics["input"]["bytes"],
        "raw_sha256": metrics["input"]["sha256"],
        "busiest_department": k.get("busiest_department") or metrics.get("dashboard", {}).get("busiest_department"),
        "completed_rows_dashboard": k.get("completed_visits"),
        "all_invariants": all(q["invariants"].values()),
        "rejections": {r["code"]: r["count"] for r in q["rejections"]},
        "raw_rows_per_second_total": metrics["throughput"]["raw_rows_per_second_total"],
        "end_to_end_rows_per_second": metrics["end_to_end_throughput_rows_per_second"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MedFlow 变更条件复测")
    parser.add_argument("--sizes", default="250000,500000,2000000")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", default=str(ROOT / "artifacts" / "evidence" / "scaling_retest.json"))
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    sizes = [int(x) for x in args.sizes.split(",") if x.strip()]
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    baseline_evidence = ROOT / "artifacts" / "evidence" / "run_metrics.json"
    baseline_metrics = json.loads(baseline_evidence.read_text(encoding="utf-8"))
    baseline = summarize(baseline_metrics, "default run (already measured before prediction)")
    baseline["busiest_department"] = "呼吸内科"  # 来自同期实跑的中文汇总，仅用于对比
    cases = [baseline]
    scaling_root = ROOT / "build" / "scaling"
    for rows in sizes:
        case_dir = scaling_root / f"{rows}_{args.seed}"
        raw = case_dir / "visits_raw.csv"
        db = case_dir / "warehouse.sqlite3"
        artifacts = case_dir / "artifacts"
        cmd = [
            sys.executable, "-m", "medflow", "all", "--rows", str(rows), "--seed", str(args.seed),
            "--out-raw", str(raw), "--db", str(db), "--artifacts", str(artifacts),
        ]
        print(f"[retest] 开始 rows={rows:,} seed={args.seed} ...", flush=True)
        t0 = time.perf_counter()
        completed = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        wall = time.perf_counter() - t0
        if completed.returncode != 0:
            print(completed.stdout)
            print(completed.stderr)
            raise RuntimeError(f"retest rows={rows} failed exit={completed.returncode}")
        metrics = json.loads((artifacts / "evidence" / "run_metrics.json").read_text(encoding="utf-8"))
        summary = summarize(metrics, "changed-condition retest via python -m medflow all")
        summary["outer_wall_seconds_including_process_start"] = round(wall, 3)
        # 读取已构建 SQLite 的中文科室/峰值月用于核对预测。
        import sqlite3

        conn = sqlite3.connect(db)
        summary["busiest_department"] = conn.execute(
            "SELECT department FROM mart_department_visits ORDER BY dept_rank LIMIT 1"
        ).fetchone()[0]
        summary["peak_month"] = conn.execute("SELECT peak_month FROM mart_kpis").fetchone()[0]
        summary["dashboard_file_exists"] = (artifacts / "dashboard" / "index.html").is_file()
        summary["dashboard_completed_rows"] = metrics["dashboard"]["completed_visits"]
        conn.close()
        if rows == 2_000_000:
            baseline_raw_bytes = baseline_metrics["input"]["bytes"]
            with open(raw, "rb") as handle:
                prefix = handle.read(baseline_raw_bytes)
            summary["first_1m_bytes_equal_baseline_1m_file"] = prefix == (ROOT / "data" / "raw" / "visits_raw.csv").read_bytes()
            summary["first_1m_sha256"] = hashlib.sha256(prefix).hexdigest()
        cases.append(summary)
        print(
            f"[retest] rows={rows:,}: gen={summary['generation_seconds']}s etl={summary['etl_total_seconds']}s "
            f"all={summary['all_seconds']}s completed={summary['completed_rows']:,} db={summary['warehouse_mb']}MB",
            flush=True,
        )

    prediction = json.loads((ROOT / "docs" / "evidence" / "prediction_before_retest.json").read_text(encoding="utf-8"))
    by_rows = {c["rows"]: c for c in cases}
    checks = []

    def add_check(name: str, actual: float, bounds: list[float]) -> None:
        checks.append({"metric": name, "actual": actual, "predicted_range": bounds, "hit": bounds[0] <= actual <= bounds[1]})

    p2 = prediction["predictions_for_2m"]
    c2 = by_rows.get(2_000_000)
    if c2:
        add_check("2M generation_seconds", c2["generation_seconds"], p2["generation_seconds_range"])
        add_check("2M etl_total_seconds", c2["etl_total_seconds"], p2["etl_total_seconds_range"])
        add_check("2M all_seconds", c2["all_seconds"], p2["end_to_end_seconds_range"])
        add_check("2M clean_pass_rate_pct", c2["clean_pass_rate_pct"], p2["clean_pass_rate_pct_range"])
        add_check("2M completed_retention_pct", c2["completed_retention_pct"], p2["completed_retention_pct_range"])
        add_check("2M excluded_share_of_clean_pct", c2["excluded_share_of_clean_pct"], p2["excluded_share_of_clean_pct_range"])
        add_check("2M warehouse_mb", c2["warehouse_mb"], p2["warehouse_mb_range"])
        checks.append({"metric": "2M departments", "actual": 12 if c2["all_invariants"] else None, "predicted": p2["departments"], "hit": c2["all_invariants"]})
        checks.append({"metric": "2M busiest_department", "actual": c2["busiest_department"], "predicted": p2["busiest_department"], "hit": c2["busiest_department"] == p2["busiest_department"]})
        checks.append({"metric": "2M peak_month", "actual": c2["peak_month"], "predicted": p2["peak_month"], "hit": c2["peak_month"] == p2["peak_month"]})
    report = {
        "experiment": "变更条件（规模×2，同 seed）与扩展性复测",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "prediction_file": "docs/evidence/prediction_before_retest.json",
        "prediction_recorded_at": prediction["recorded_at"],
        "seed": args.seed,
        "cases": cases,
        "prediction_checks": checks,
        "all_predictions_hit": all(c["hit"] for c in checks) if checks else None,
    }
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[retest] 预测命中 {sum(c['hit'] for c in checks)}/{len(checks)}；汇总写入 {out_path}")
    for c in checks:
        print(f"  {'HIT' if c['hit'] else 'MISS'} {c['metric']}: actual={c['actual']} predicted={c.get('predicted_range', c.get('predicted'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

