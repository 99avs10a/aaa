"""MedFlow Insight 命令行入口：generate / etl / dashboard / all。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__
from .constants import DEFAULT_ROWS, DEFAULT_SEED, OBS_WINDOW_LABEL
from .dashboard import build_dashboard
from .generator import generate_raw_visits, write_metadata
from .pipeline import run_pipeline


def _print_generation(meta: dict, elapsed: float, out_path: Path) -> None:
    print(f"[生成] {meta['generator']} · seed={meta['seed']} · rows={meta['rows']:,} → {out_path}")
    print(f"[生成] 耗时 {elapsed:.3f}s | 大小 {meta['bytes']:,} 字节 | SHA-256 {meta['sha256']}")


def _generate(rows: int, seed: int, out: str | Path) -> tuple[dict, float]:
    out_path = Path(out)
    t0 = time.perf_counter()
    meta = generate_raw_visits(rows=rows, seed=seed, out_path=out_path)
    elapsed = time.perf_counter() - t0
    write_metadata(meta, out_path.with_suffix(".meta.json"))
    return meta, elapsed


def cmd_generate(args: argparse.Namespace) -> int:
    meta, elapsed = _generate(args.rows, args.seed, args.out)
    _print_generation(meta, elapsed, Path(args.out))
    return 0


def cmd_etl(args: argparse.Namespace) -> int:
    run_pipeline(args.input, args.db, args.artifacts)
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    build_dashboard(args.db, args.out)
    return 0


def cmd_all(args: argparse.Namespace) -> int:
    t_all = time.perf_counter()
    raw_path = Path(args.out_raw)
    artifacts = Path(args.artifacts)
    meta, gen_elapsed = _generate(args.rows, args.seed, raw_path)
    _print_generation(meta, gen_elapsed, raw_path)
    metrics = run_pipeline(raw_path, args.db, artifacts)
    dash_out = artifacts / "dashboard" / "index.html"
    built = build_dashboard(args.db, dash_out)
    all_elapsed = time.perf_counter() - t_all

    # 将生成阶段与端到端耗时补充进运行证据（保持指标 JSON 单一入口）。
    evidence_path = artifacts / "evidence" / "run_metrics.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence["generation"] = {
        "generator": meta["generator"],
        "seed": meta["seed"],
        "rows": meta["rows"],
        "bytes": meta["bytes"],
        "sha256": meta["sha256"],
        "elapsed_seconds": round(gen_elapsed, 4),
        "throughput_rows_per_second": round(meta["rows"] / gen_elapsed, 1),
        "output_file": str(raw_path),
        "metadata_file": str(raw_path.with_suffix(".meta.json")),
    }
    evidence["pipeline_seconds"] = round(sum(
        metrics["phases_seconds"][k]
        for k in ("extract_clean_load", "indexes_and_marts", "insert_run_ledger", "export_csv")
    ), 4)
    evidence["all_seconds"] = round(all_elapsed, 4)
    evidence["dashboard"] = {
        "file": str(dash_out),
        "bytes": built["bytes"],
        "departments": built["departments"],
        "months": built["months"],
        "completed_visits": built["completed_visits"],
    }
    evidence["end_to_end_throughput_rows_per_second"] = round(meta["rows"] / all_elapsed, 1)
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[完成] 生成 {gen_elapsed:.3f}s + 管线 {metrics['phases_seconds']['total_to_commit']:.3f}s；端到端 {all_elapsed:.3f}s")
    print(f"[完成] 看板: {dash_out}")
    print(f"[完成] 指标: {artifacts / 'tables'}/*.csv ；证据: {evidence_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="medflow",
        description="MedFlow Insight — 基于医疗大数据的临床分析系统（题号04 · 合成数据 · 离线可复现）",
    )
    parser.add_argument("--version", action="version", version=f"MedFlow Insight {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="{generate,etl,dashboard,all}")

    g = sub.add_parser("generate", help="生成确定性合成原始就诊记录 CSV 与元数据")
    g.add_argument("--rows", type=int, default=DEFAULT_ROWS, help=f"原始记录行数（默认 {DEFAULT_ROWS:,}）")
    g.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"随机种子（默认 {DEFAULT_SEED}）")
    g.add_argument("--out", default="data/raw/visits_raw.csv", help="输出 CSV 路径")
    g.set_defaults(func=cmd_generate)

    e = sub.add_parser("etl", help="流式清洗 → SQLite 数仓 → 集市/CSV/质量证据")
    e.add_argument("--input", default="data/raw/visits_raw.csv", help="输入原始 CSV")
    e.add_argument("--db", default="build/medflow.sqlite3", help="输出 SQLite 数仓路径")
    e.add_argument("--artifacts", default="artifacts", help="产物目录（tables/evidence）")
    e.set_defaults(func=cmd_etl)

    d = sub.add_parser("dashboard", help="从 SQLite 数仓生成自包含离线 HTML 看板")
    d.add_argument("--db", default="build/medflow.sqlite3", help="已构建的 SQLite 数仓")
    d.add_argument("--out", default="artifacts/dashboard/index.html", help="输出 HTML 路径")
    d.set_defaults(func=cmd_dashboard)

    a = sub.add_parser("all", help="一键执行 generate → etl → dashboard，并写入端到端运行指标")
    a.add_argument("--rows", type=int, default=DEFAULT_ROWS, help=f"原始记录行数（默认 {DEFAULT_ROWS:,}）")
    a.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"随机种子（默认 {DEFAULT_SEED}）")
    a.add_argument("--out-raw", default="data/raw/visits_raw.csv", help="原始 CSV 输出路径")
    a.add_argument("--db", default="build/medflow.sqlite3", help="SQLite 数仓路径")
    a.add_argument("--artifacts", default="artifacts", help="产物根目录")
    a.set_defaults(func=cmd_all)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("[中断] 用户取消执行", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI 边界统一给出可定位中文错误
        print(f"[错误] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

