"""分析集市导出：将 SQLite 中的预聚合指标导出为可分享 UTF-8-SIG CSV。"""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Sequence

from .constants import REJECT_LABELS, REJECT_ORDER


def yuan(cents: int | float | None) -> str:
    """整数分 → 两位小数元的字符串（仅用于展示/导出，不做再次计算）。"""

    if cents is None:
        return ""
    return f"{(int(cents) / 100):.2f}"


def write_csv(path: Path, header: Sequence[str], rows: Iterable[Sequence[Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow(row)
            count += 1
    return count


def export_tables(conn: sqlite3.Connection, tables_dir: str | Path) -> dict[str, int]:
    """导出全部可分享指标表，返回每个文件的记录行数（不含表头）。"""

    out = Path(tables_dir)
    out.mkdir(parents=True, exist_ok=True)
    exported: dict[str, int] = {}

    rows = conn.execute(
        "SELECT dept_rank, department, visits, share_pct, total_fee_cents, avg_fee_cents, "
        "peak_month, peak_month_visits FROM mart_department_visits ORDER BY dept_rank"
    ).fetchall()
    exported["department_visits.csv"] = write_csv(
        out / "department_visits.csv",
        ["rank", "department", "visits", "share_pct", "total_fee_yuan", "avg_fee_yuan", "peak_month", "peak_month_visits"],
        [
            (r["dept_rank"], r["department"], r["visits"], r["share_pct"], yuan(r["total_fee_cents"]),
             yuan(r["avg_fee_cents"]), r["peak_month"], r["peak_month_visits"])
            for r in rows
        ],
    )

    rows = conn.execute(
        "SELECT month, visits, share_pct, active_days, avg_daily_visits, total_fee_cents "
        "FROM mart_monthly_visits ORDER BY month"
    ).fetchall()
    exported["monthly_visits.csv"] = write_csv(
        out / "monthly_visits.csv",
        ["month", "visits", "share_pct", "active_days", "avg_daily_visits", "total_fee_yuan"],
        [(r["month"], r["visits"], r["share_pct"], r["active_days"], r["avg_daily_visits"], yuan(r["total_fee_cents"])) for r in rows],
    )

    rows = conn.execute(
        "SELECT month, department, visits FROM mart_monthly_department ORDER BY month, department"
    ).fetchall()
    exported["monthly_department.csv"] = write_csv(
        out / "monthly_department.csv",
        ["month", "department", "visits"],
        [(r["month"], r["department"], r["visits"]) for r in rows],
    )

    rows = conn.execute(
        "SELECT visit_date, visits, total_fee_cents FROM mart_daily_visits ORDER BY visit_date"
    ).fetchall()
    exported["daily_visits.csv"] = write_csv(
        out / "daily_visits.csv",
        ["visit_date", "visits", "total_fee_yuan"],
        [(r["visit_date"], r["visits"], yuan(r["total_fee_cents"])) for r in rows],
    )

    rows = conn.execute(
        "SELECT hour, visits, share_pct, active_days, avg_visits_per_active_day "
        "FROM mart_hourly_visits ORDER BY hour"
    ).fetchall()
    hourly = {r["hour"]: r for r in rows}
    exported["hourly_visits.csv"] = write_csv(
        out / "hourly_visits.csv",
        ["hour", "visits", "share_pct", "avg_visits_per_active_day"],
        [
            (
                h,
                hourly[h]["visits"] if h in hourly else 0,
                hourly[h]["share_pct"] if h in hourly else 0.0,
                hourly[h]["avg_visits_per_active_day"] if h in hourly else 0.0,
            )
            for h in range(24)
        ],
    )

    rows = conn.execute(
        "SELECT sort_order, age_group, visits, share_pct FROM mart_age_groups ORDER BY sort_order"
    ).fetchall()
    exported["age_groups.csv"] = write_csv(
        out / "age_groups.csv",
        ["sort_order", "age_group", "visits", "share_pct"],
        [(r["sort_order"], r["age_group"], r["visits"], r["share_pct"]) for r in rows],
    )

    rows = conn.execute(
        "SELECT gender, visits, share_pct FROM mart_gender_visits ORDER BY visits DESC, gender"
    ).fetchall()
    exported["gender_visits.csv"] = write_csv(
        out / "gender_visits.csv",
        ["gender", "visits", "share_pct"],
        [(r["gender"], r["visits"], r["share_pct"]) for r in rows],
    )

    rows = conn.execute(
        "SELECT insurance_type, visits, share_pct, avg_fee_cents "
        "FROM mart_insurance_visits ORDER BY visits DESC, insurance_type"
    ).fetchall()
    exported["insurance_visits.csv"] = write_csv(
        out / "insurance_visits.csv",
        ["insurance_type", "visits", "share_pct", "avg_fee_yuan"],
        [(r["insurance_type"], r["visits"], r["share_pct"], yuan(r["avg_fee_cents"])) for r in rows],
    )

    raw_rows = conn.execute("SELECT raw_rows FROM etl_run WHERE run_id = 1").fetchone()["raw_rows"]
    counts = {
        r["reject_code"]: r["rejected_rows"]
        for r in conn.execute("SELECT reject_code, rejected_rows FROM etl_reject_stats").fetchall()
    }
    exported["quality_rejections.csv"] = write_csv(
        out / "quality_rejections.csv",
        ["reject_code", "reject_label", "rejected_rows", "share_of_raw_pct"],
        [
            (code, REJECT_LABELS[code], counts.get(code, 0), round(counts.get(code, 0) * 100.0 / raw_rows, 3) if raw_rows else 0.0)
            for code in REJECT_ORDER
        ],
    )
    return exported


def fetch_dicts(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    cursor = conn.execute(sql, params)
    columns = [d[0] for d in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def fetch_one(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> dict[str, Any]:
    cursor = conn.execute(sql, params)
    columns = [d[0] for d in cursor.description]
    row = cursor.fetchone()
    if row is None:
        raise LookupError("查询未返回任何行")
    return dict(zip(columns, row))

