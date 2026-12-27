"""离线临床分析看板：仅读取 SQLite 集市，确定性渲染自包含 HTML + 内联 SVG。"""

from __future__ import annotations

import html
import math
import sqlite3
from calendar import monthrange
from pathlib import Path
from typing import Any, Iterable

from . import __version__
from .constants import (
    COMPLETED_STATUS,
    EXCLUDED_STATUSES,
    MONTH_LABELS,
    REJECT_LABELS,
    REJECT_ORDER,
)

_ASSET_DIR = Path(__file__).with_name("assets")

_ICON_PATHS = {
    "activity": '<path d="M2.5 12h4.2l2.2-7 4.1 14 2.2-7h4.3"/>',
    "hospital": '<path d="M4 21V6.5A1.5 1.5 0 0 1 5.5 5h13A1.5 1.5 0 0 1 20 6.5V21"/><path d="M9 21v-4.5h6V21M12 8v6M9 11h6M2.5 21h19"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/><path d="M8 3v4M16 3v4M3.5 10h17"/>',
    "coin": '<circle cx="12" cy="12" r="8.8"/><path d="M8.8 8.2 12 12l3.2-3.8M8.5 12.3h7M8.5 15.2h7M12 12v5.2"/>',
    "shield": '<path d="M12 2.8 19 5.8v5.7c0 4.5-2.8 7.9-7 9.7-4.2-1.8-7-5.2-7-9.7V5.8z"/><path d="m8.5 11.8 2.3 2.3 4.7-5"/>',
    "bar": '<path d="M4.5 20V11M12 20V5M19.5 20v-6.5"/>',
    "trend": '<path d="m3 17 5.7-5.7 3.8 3.8 7.4-8"/><path d="M14.3 7h5.6v5.6"/>',
    "grid": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
    "clock": '<circle cx="12" cy="12" r="8.8"/><path d="M12 7.2V12l3.2 2"/>',
    "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-5.6 6-5.6s6 2.3 6 5.6"/><path d="M16 5.2a3 3 0 0 1 0 5.8M17.5 14.8c2 .7 3.5 2.5 3.5 5.2"/>',
    "list": '<path d="M8 6.5h12M8 12h12M8 17.5h12"/><circle cx="4" cy="6.5" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="17.5" r="1"/>',
    "spark": '<path d="m12 2.8 2.3 5.4 5.9.5-4.5 3.8 1.4 5.7L12 15.2l-5.1 3 1.4-5.7-4.5-3.8 5.9-.5z"/>',
}


def _icon(name: str, size: int = 20, stroke: float = 1.8) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f"{_ICON_PATHS[name]}</svg>"
    )


def _e(value: Any) -> str:
    return html.escape(str(value), quote=True)


def fmt_int(value: int | float) -> str:
    return f"{int(value):,}"


def fmt_money(cents: int | float) -> str:
    return f"¥{int(cents) / 100:,.2f}"


def fmt_wan(value: int | float, digits: int = 1) -> str:
    if value >= 10_000:
        return f"{value / 10_000:.{digits}f}万"
    return f"{value:,.0f}"


def _month_label(month: str) -> str:
    return f"{int(month[5:7])}月"


def _compact_axis(value: float) -> str:
    if value == 0:
        return "0"
    if value >= 10_000:
        text = f"{value / 10_000:.1f}".rstrip("0").rstrip(".")
        return f"{text}万"
    if value >= 1_000:
        text = f"{value / 1_000:.1f}".rstrip("0").rstrip(".")
        return f"{text}千"
    return f"{value:g}"


def _nice_ceil(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    magnitude = 10.0**exponent
    fraction = value / magnitude
    for nice in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if fraction <= nice + 1e-9:
            return nice * magnitude
    return 10.0 * magnitude


def _axis_ticks(max_value: int | float, target: int = 4) -> tuple[list[float], float]:
    raw_step = max_value / target
    exponent = math.floor(math.log10(raw_step)) if raw_step > 0 else 0
    magnitude = 10.0**exponent
    step = magnitude
    for mult in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if mult * magnitude >= raw_step:
            step = mult * magnitude
            break
    top = math.ceil(max_value / step - 1e-9) * step
    if top <= 0:
        top = step
    ticks = [i * step for i in range(int(round(top / step)) + 1)]
    return ticks, top


def load_dashboard_data(db_path: str | Path) -> dict[str, Any]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    run = dict(conn.execute("SELECT * FROM etl_run WHERE run_id = 1").fetchone())
    kpis = dict(conn.execute("SELECT * FROM mart_kpis").fetchone())
    departments = [dict(r) for r in conn.execute("SELECT * FROM mart_department_visits ORDER BY dept_rank")]
    monthly = [dict(r) for r in conn.execute("SELECT * FROM mart_monthly_visits ORDER BY month")]
    monthly_department = [
        dict(r)
        for r in conn.execute("SELECT month, department, visits FROM mart_monthly_department ORDER BY month, department")
    ]
    hourly = [dict(r) for r in conn.execute("SELECT * FROM mart_hourly_visits ORDER BY hour")]
    by_hour = {r["hour"]: r for r in hourly}
    hourly_full = [
        {
            "hour": h,
            "visits": by_hour[h]["visits"] if h in by_hour else 0,
            "share_pct": by_hour[h]["share_pct"] if h in by_hour else 0.0,
            "avg_visits_per_active_day": by_hour[h]["avg_visits_per_active_day"] if h in by_hour else 0.0,
        }
        for h in range(24)
    ]
    age_groups = [dict(r) for r in conn.execute("SELECT * FROM mart_age_groups ORDER BY sort_order")]
    genders = [dict(r) for r in conn.execute("SELECT * FROM mart_gender_visits ORDER BY visits DESC, gender")]
    insurance = [dict(r) for r in conn.execute("SELECT * FROM mart_insurance_visits ORDER BY visits DESC, insurance_type")]
    status_counts = {
        r["status"]: r["n"]
        for r in conn.execute("SELECT status, COUNT(*) AS n FROM fact_visit GROUP BY status")
    }
    reject_counts = {
        r["reject_code"]: r["rejected_rows"]
        for r in conn.execute("SELECT reject_code, rejected_rows FROM etl_reject_stats")
    }
    conn.close()

    raw_rows = run["raw_rows"]
    rejected_rows = run["rejected_rows"]
    clean_rows = run["clean_rows"]
    completed_rows = run["completed_rows"]
    excluded_rows = run["excluded_non_completed_rows"]

    rejections = [
        {
            "code": code,
            "label": REJECT_LABELS[code],
            "count": reject_counts.get(code, 0),
            "share_pct": round(reject_counts.get(code, 0) * 100.0 / raw_rows, 3),
        }
        for code in REJECT_ORDER
    ]
    invariants = {
        "raw_eq_clean_plus_rejected": raw_rows == clean_rows + rejected_rows,
        "clean_eq_completed_plus_excluded": clean_rows == completed_rows + excluded_rows,
        "sum_rejections_eq_rejected": sum(r["count"] for r in rejections) == rejected_rows,
        "mart_total_eq_completed": kpis["total_visits"] == completed_rows,
    }
    if not all(invariants.values()):
        raise ValueError(f"数仓对账不变量失败，拒绝生成看板: {invariants}")

    quality = {
        "raw_rows": raw_rows,
        "rejected_rows": rejected_rows,
        "clean_rows": clean_rows,
        "completed_rows": completed_rows,
        "excluded_rows": excluded_rows,
        "reject_rate_pct": rejected_rows * 100.0 / raw_rows,
        "clean_pass_rate_pct": clean_rows * 100.0 / raw_rows,
        "completion_rate_of_clean_pct": completed_rows * 100.0 / clean_rows,
        "completed_retention_pct": completed_rows * 100.0 / raw_rows,
        "rejections": rejections,
        "soft": {
            "dept_normalized_rows": run["dept_normalized_rows"],
            "age_imputed_rows": run["age_imputed_rows"],
            "gender_imputed_rows": run["gender_imputed_rows"],
            "insurance_imputed_rows": run["insurance_imputed_rows"],
            "diagnosis_fallback_rows": run["diagnosis_fallback_rows"],
        },
        "status_counts": status_counts,
        "invariants": invariants,
    }
    return {
        "version": __version__,
        "run": run,
        "kpis": kpis,
        "departments": departments,
        "monthly": monthly,
        "monthly_department": monthly_department,
        "hourly": hourly_full,
        "age_groups": age_groups,
        "genders": genders,
        "insurance": insurance,
        "quality": quality,
    }


def _svg_department_bars(departments: list[dict[str, Any]]) -> str:
    width, row_h, top = 700, 40, 8
    height = top + len(departments) * row_h + 4
    bar_x, bar_max = 150, 360
    max_visits = max(d["visits"] for d in departments)
    parts = [
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="各科室完成就诊量排行">',
        '<defs>'
        '<linearGradient id="deptBar" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#0b7c77"/><stop offset="0.55" stop-color="#12a399"/><stop offset="1" stop-color="#4ed3c2"/>'
        '</linearGradient></defs>',
    ]
    for i, d in enumerate(departments):
        cy = top + i * row_h + row_h / 2
        bar_y = cy - 8
        bar_w = max(7.0, d["visits"] / max_visits * bar_max)
        opacity = max(0.72, 0.98 - i * 0.022)
        parts.append(
            f'<g><title>{_e(d["department"])}：{fmt_int(d["visits"])} 人次，占 {d["share_pct"]:.2f}%</title>'
            f'<text x="12" y="{cy + 4:.1f}" font-size="11" font-weight="700" fill="#8aa2b4" letter-spacing="0.03em">{i + 1:02d}</text>'
            f'<text x="38" y="{cy + 5:.1f}" font-size="14.5" font-weight="600" fill="#17324a">{_e(d["department"])}</text>'
            f'<rect x="{bar_x}" y="{bar_y:.1f}" width="{bar_max}" height="16" rx="8" fill="#edf4f6"/>'
            f'<rect x="{bar_x}" y="{bar_y:.1f}" width="{bar_w:.2f}" height="16" rx="8" fill="url(#deptBar)" fill-opacity="{opacity:.2f}"/>'
            f'<text x="596" y="{cy + 5:.1f}" font-size="15.5" font-weight="700" fill="#102a43" text-anchor="end">{fmt_int(d["visits"])}</text>'
            f'<text x="696" y="{cy + 5:.1f}" font-size="12" font-weight="600" fill="#6b8499" text-anchor="end">{d["share_pct"]:.2f}%</text>'
            f'</g>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _smooth_path(points: list[tuple[float, float]]) -> str:
    if not points:
        return ""
    path = [f"M {points[0][0]:.2f} {points[0][1]:.2f}"]
    n = len(points)
    for i in range(n - 1):
        p0 = points[max(i - 1, 0)]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[min(i + 2, n - 1)]
        c1x = p1[0] + (p2[0] - p0[0]) / 6.0
        c1y = p1[1] + (p2[1] - p0[1]) / 6.0
        c2x = p2[0] - (p3[0] - p1[0]) / 6.0
        c2y = p2[1] - (p3[1] - p1[1]) / 6.0
        path.append(f"C {c1x:.2f} {c1y:.2f}, {c2x:.2f} {c2y:.2f}, {p2[0]:.2f} {p2[1]:.2f}")
    return " ".join(path)


def _svg_monthly_trend(monthly: list[dict[str, Any]]) -> str:
    width, height = 580, 334
    left, right, top, bottom = 54, 32, 38, 38
    plot_w = width - left - right
    plot_h = height - top - bottom
    baseline = top + plot_h
    values = [m["visits"] for m in monthly]
    ticks, y_max = _axis_ticks(max(values), target=4)
    parts = [
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="月度完成就诊量趋势">',
        '<defs><linearGradient id="areaTeal" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#14b8a6" stop-opacity="0.30"/><stop offset="1" stop-color="#14b8a6" stop-opacity="0.015"/>'
        '</linearGradient>'
        '<linearGradient id="lineTeal" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#0b7c77"/><stop offset="1" stop-color="#14b8a6"/>'
        '</linearGradient></defs>',
    ]
    for tick in ticks:
        y = top + plot_h * (1 - tick / y_max)
        parts.append(
            f'<line x1="{left}" y1="{y:.2f}" x2="{width - right}" y2="{y:.2f}" stroke="#e7eff3" stroke-width="1"/>'
            f'<text x="{left - 10}" y="{y + 4:.2f}" font-size="10.5" fill="#7b95a8" text-anchor="end">{_compact_axis(tick)}</text>'
        )
    n = len(monthly)
    xs = [left + plot_w * i / (n - 1) for i in range(n)]
    pts = [(xs[i], top + plot_h * (1 - values[i] / y_max)) for i in range(n)]
    line = _smooth_path(pts)
    area = f"{line} L {pts[-1][0]:.2f} {baseline:.2f} L {pts[0][0]:.2f} {baseline:.2f} Z"
    parts.append(f'<path d="{area}" fill="url(#areaTeal)"/>')
    parts.append(f'<path d="{line}" fill="none" stroke="url(#lineTeal)" stroke-width="3.2" stroke-linecap="round"/>')
    peak_index = values.index(max(values))
    for i, (x, y) in enumerate(pts):
        is_peak = i == peak_index
        parts.append(
            f'<g><title>{MONTH_LABELS[i]}：{fmt_int(values[i])} 人次</title>'
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{5.6 if is_peak else 4.2}" fill="{"#f59e0b" if is_peak else "#ffffff"}" '
            f'stroke="{"#ffffff" if is_peak else "#0d9488"}" stroke-width="{2.4 if is_peak else 2.4}"/>'
            f'<text x="{x:.2f}" y="{y - 13:.2f}" font-size="10.5" font-weight="{700 if is_peak else 600}" '
            f'fill="{"#0b6b65" if is_peak else "#5d7a8e"}" text-anchor="middle">{values[i] / 10_000:.1f}万</text>'
            f'<text x="{x:.2f}" y="{height - 13}" font-size="11.5" font-weight="{700 if is_peak else 500}" '
            f'fill="{"#0b6b65" if is_peak else "#6b8499"}" text-anchor="middle">{i + 1}月</text></g>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _heat_color(t: float) -> str:
    t = max(0.0, min(1.0, t))
    start = (232, 245, 243)
    end = (13, 124, 120)
    rgb = tuple(round(start[i] + (end[i] - start[i]) * t) for i in range(3))
    return f"rgb({rgb[0]},{rgb[1]},{rgb[2]})"


def _svg_heatmap(data: dict[str, Any]) -> str:
    departments = data["departments"]
    months = [m["month"] for m in data["monthly"]]
    cell: dict[tuple[str, str], int] = {
        (r["month"], r["department"]): r["visits"] for r in data["monthly_department"]
    }
    width = 1280
    x0, top, row_h, cell_w, cell_h, gap_x = 110, 42, 35, 84, 27, 6
    height = top + len(departments) * row_h + 8
    all_values = list(cell.values())
    vmin, vmax = min(all_values), max(all_values)
    span = max(1, vmax - vmin)
    parts = [
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="科室与月份就诊量热力图">'
    ]
    for c, month in enumerate(months):
        cx = x0 + c * (cell_w + gap_x) + cell_w / 2
        parts.append(f'<text x="{cx:.1f}" y="24" font-size="12" font-weight="600" fill="#6b8499" text-anchor="middle">{_month_label(month)}</text>')
    parts.append(f'<text x="{width - 46}" y="24" font-size="11.5" font-weight="700" fill="#6b8499" text-anchor="middle">科室合计</text>')
    for r, dept in enumerate(departments):
        name = dept["department"]
        y = top + r * row_h
        cy = y + cell_h / 2 + 4.5
        total = sum(cell.get((m, name), 0) for m in months)
        parts.append(f'<text x="4" y="{cy:.1f}" font-size="13.5" font-weight="600" fill="#1f3b53">{_e(name)}</text>')
        for c, month in enumerate(months):
            value = cell.get((month, name), 0)
            t = (value - vmin) / span
            fill = _heat_color(t)
            text_fill = "#ffffff" if t > 0.76 else "#173b4c"
            x = x0 + c * (cell_w + gap_x)
            parts.append(
                f'<g><title>{_e(name)} · {_month_label(month)}：{fmt_int(value)} 人次</title>'
                f'<rect x="{x}" y="{y}" width="{cell_w}" height="{cell_h}" rx="8" fill="{fill}"/>'
                f'<text x="{x + cell_w / 2}" y="{cy:.1f}" font-size="12" font-weight="600" fill="{text_fill}" text-anchor="middle">{fmt_int(value)}</text></g>'
            )
        parts.append(f'<text x="{width - 6}" y="{cy:.1f}" font-size="13.5" font-weight="700" fill="#143c52" text-anchor="end">{fmt_int(total)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _svg_hourly(hourly: list[dict[str, Any]]) -> str:
    width, height = 620, 286
    left, right, top, bottom = 48, 16, 36, 36
    plot_w = width - left - right
    plot_h = height - top - bottom
    baseline = top + plot_h
    values = [h["visits"] for h in hourly]
    ticks, y_max = _axis_ticks(max(values), target=3)
    n = len(hourly)
    slot = plot_w / n
    bar_w = 13.0
    peak_hour = max(hourly, key=lambda h: h["visits"])["hour"]
    parts = [
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="完成就诊量按小时分布">',
        '<defs><linearGradient id="hourBar" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#16a79c"/><stop offset="1" stop-color="#6fd8cd"/></linearGradient>'
        '<linearGradient id="peakBar" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#f59e0b"/><stop offset="1" stop-color="#fcd38d"/></linearGradient></defs>',
    ]
    for tick in ticks:
        y = top + plot_h * (1 - tick / y_max)
        parts.append(
            f'<line x1="{left}" y1="{y:.2f}" x2="{width - right}" y2="{y:.2f}" stroke="#e7eff3" stroke-width="1"/>'
            f'<text x="{left - 9}" y="{y + 4:.2f}" font-size="10.5" fill="#7b95a8" text-anchor="end">{_compact_axis(tick)}</text>'
        )
    for hour, visits in enumerate(values):
        x = left + hour * slot + (slot - bar_w) / 2
        h = max(0.0, visits / y_max * plot_h)
        y = baseline - h
        is_peak = hour == peak_hour
        fill = "url(#peakBar)" if is_peak else "url(#hourBar)"
        opacity = 1.0 if is_peak else max(0.48, min(0.95, 0.48 + (visits / max(values)) * 0.42))
        parts.append(
            f'<g><title>{hour:02d}:00–{(hour + 1) % 24:02d}:00：{fmt_int(visits)} 人次</title>'
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{bar_w}" height="{h:.2f}" rx="4.5" fill="{fill}" fill-opacity="{opacity:.2f}"/></g>'
        )
    peak_x = left + peak_hour * slot + slot / 2
    peak_y = baseline - values[peak_hour] / y_max * plot_h
    label_y = max(14.0, peak_y - 11)
    parts.append(
        f'<text x="{peak_x:.2f}" y="{label_y:.2f}" font-size="11" font-weight="700" fill="#b36a0a" text-anchor="middle">峰值 {peak_hour}时</text>'
    )
    for hour in (0, 3, 6, 9, 12, 15, 18, 21, 23):
        cx = left + hour * slot + slot / 2
        parts.append(
            f'<text x="{cx:.2f}" y="{height - 12}" font-size="10.5" font-weight="{"700" if hour == peak_hour else "500"}" '
            f'fill="{"#0b6b65" if hour == peak_hour else "#7b95a8"}" text-anchor="middle">{hour:02d}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _kpi_card(label: str, value: str, note_html: str, icon_name: str, primary: bool = False) -> str:
    cls = "kpi primary" if primary else "kpi"
    return (
        f'<article class="{cls}"><div class="kpi-top"><span class="kpi-label">{_e(label)}</span>'
        f'<span class="kpi-icon">{_icon(icon_name, 19)}</span></div>'
        f'<div class="kpi-value">{value}</div><div class="kpi-note">{note_html}</div></article>'
    )


def _render_kpis(data: dict[str, Any]) -> str:
    k = data["kpis"]
    q = data["quality"]
    cards = [
        _kpi_card(
            "完成就诊人次",
            fmt_int(k["total_visits"]),
            f'<span class="trend-up">占原始 {q["completed_retention_pct"]:.2f}%</span> 已完成口径 · 已去重',
            "activity",
            primary=True,
        ),
        _kpi_card("覆盖临床科室", f'{k["departments_with_visits"]}', "个科室均有完成记录 · 12 个规范科室", "hospital"),
        _kpi_card("日均就诊量", f'{k["avg_daily_visits"]:,.1f}', f'按 {k["active_days"]} 个活跃日摊平 · 人次/日', "calendar"),
        _kpi_card("次均费用", fmt_money(k["avg_fee_cents"]), f'完成就诊均值 · 总收入 {fmt_money(k["total_fee_cents"])}', "coin"),
        _kpi_card(
            "技术清洗通过率",
            f'{q["clean_pass_rate_pct"]:.2f}%',
            f'<span class="trend-up trend-warn">隔离 {fmt_int(q["rejected_rows"])} 行</span> 拒绝率 {q["reject_rate_pct"]:.2f}%',
            "shield",
        ),
    ]
    return "".join(cards)


def _render_monthly_foot(monthly: list[dict[str, Any]]) -> str:
    quarters = []
    for q in range(4):
        quarters.append(sum(m["visits"] for m in monthly[q * 3 : q * 3 + 3]))
    hottest = quarters.index(max(quarters))
    quarter_html = "".join(
        f'<div class="quarter{" hot" if i == hottest else ""}"><div class="q-label">Q{i + 1} 季度</div>'
        f'<div class="q-value">{fmt_int(v)}</div></div>'
        for i, v in enumerate(quarters)
    )
    peak = max(monthly, key=lambda m: m["visits"])
    trough = min(monthly, key=lambda m: m["visits"])
    spread = (peak["visits"] - trough["visits"]) / trough["visits"] * 100
    return (
        f'<div class="quarter-grid">{quarter_html}</div>'
        f'<div class="trend-stats"><span>最高月 <b class="accent">{_month_label(peak["month"])} · {fmt_int(peak["visits"])}</b></span>'
        f'<span>最低月 <b>{_month_label(trough["month"])} · {fmt_int(trough["visits"])}</b></span>'
        f'<span>峰谷差 <b>+{spread:.1f}%</b></span></div>'
    )


def _render_age(data: dict[str, Any]) -> str:
    groups = data["age_groups"]
    max_visits = max(g["visits"] for g in groups) or 1
    colors = ["#f59e0b", "#14b8a6", "#3b82f6", "#0f5e7a", "#9fb2c1"]
    rows = []
    for i, g in enumerate(groups):
        width = max(2.0, g["visits"] / max_visits * 100.0) if g["visits"] else 0.0
        rows.append(
            f'<div class="age-row"><div class="age-label">{_e(g["age_group"])}</div>'
            f'<div class="age-track"><div class="age-fill" style="width:{width:.2f}%;background:{colors[i % len(colors)]}"></div></div>'
            f'<div class="age-value"><b>{fmt_int(g["visits"])}</b><span>{g["share_pct"]:.2f}%</span></div></div>'
        )
    chips = []
    for g in data["genders"]:
        chips.append(f'<span class="comp-chip">{_e(g["gender"])} <b>{g["share_pct"]:.2f}%</b></span>')
    for ins in data["insurance"]:
        chips.append(f'<span class="comp-chip">{_e(ins["insurance_type"])} <b>{ins["share_pct"]:.2f}%</b></span>')
    return "".join(rows) + f'<div class="mini-composition">{"".join(chips)}</div>'


def _render_quality(data: dict[str, Any]) -> str:
    q = data["quality"]
    rejections = q["rejections"]
    max_count = max((r["count"] for r in rejections), default=1) or 1
    short_labels = {"E05": "类型/状态不在枚举内"}
    reject_html = "".join(
        f'<div class="reject-row"><span class="reject-code">{r["code"]}</span>'
        f'<span class="reject-name" title="{_e(r["label"])}">{_e(short_labels.get(r["code"], r["label"].split("（")[0]))}</span>'
        f'<div class="reject-track"><div class="reject-fill" style="width:{max(1.5 if r["count"] else 0.0, r["count"] / max_count * 100):.2f}%"></div></div>'
        f'<div class="reject-value">{fmt_int(r["count"])}<span>{r["share_pct"]:.2f}%</span></div></div>'
        for r in rejections
    )
    status = q["status_counts"]
    excluded_detail = " · ".join(f"{s} {fmt_int(status.get(s, 0))}" for s in EXCLUDED_STATUSES)
    soft = q["soft"]
    soft_items = [
        ("科室名称归一", soft["dept_normalized_rows"]),
        ("年龄归入未知", soft["age_imputed_rows"]),
        ("性别归入未知", soft["gender_imputed_rows"]),
        ("医保归入未知", soft["insurance_imputed_rows"]),
        ("诊断归入未分类", soft["diagnosis_fallback_rows"]),
    ]
    soft_html = "".join(f'<span class="soft-chip">{name} <b>{fmt_int(n)}</b> 行</span>' for name, n in soft_items)
    checks = [
        ("raw = clean + rejected", q["invariants"]["raw_eq_clean_plus_rejected"]),
        ("clean = completed + excluded", q["invariants"]["clean_eq_completed_plus_excluded"]),
        ("Σ拒绝原因 = rejected", q["invariants"]["sum_rejections_eq_rejected"]),
        ("Σ科室完成量 = completed", q["invariants"]["mart_total_eq_completed"]),
    ]
    checks_html = "".join(
        f'<span class="check"><span class="check-mark">✓</span>{_e(label)}</span>' for label, ok in checks if ok
    )
    return (
        f'<div class="quality-top"><div class="quality-left">'
        f'<div class="subhead"><h3>技术清洗漏斗</h3><span>单位：行 · 硬规则按优先级命中</span></div>'
        f'<div class="funnel">'
        f'<div class="stage dark"><div class="s-label">原始合成记录</div><div class="s-value">{fmt_int(q["raw_rows"])}</div><div class="s-rate">RAW · 100.00%</div></div>'
        f'<div class="funnel-arrow">→</div>'
        f'<div class="stage warm"><div class="s-label">通过硬规则 E01–E06</div><div class="s-value">{fmt_int(q["clean_rows"])}</div><div class="s-rate">技术有效 · 通过率 {q["clean_pass_rate_pct"]:.2f}%</div></div>'
        f'<div class="funnel-arrow">→</div>'
        f'<div class="stage"><div class="s-label">计入科室就诊量</div><div class="s-value">{fmt_int(q["completed_rows"])}</div><div class="s-rate">status=已完成 · 占有效 {q["completion_rate_of_clean_pct"]:.2f}%</div></div>'
        f'</div>'
        f'<div class="loss-row">'
        f'<div class="loss-pill"><span class="loss-icon">⊘</span><div class="loss-text"><div class="loss-title">技术隔离<b>{fmt_int(q["rejected_rows"])}</b>行 · {q["reject_rate_pct"]:.2f}%</div><div class="loss-detail">写入 quarantine_visit，保留源行号与原始记录</div></div></div>'
        f'<div class="loss-pill business"><span class="loss-icon">↷</span><div class="loss-text"><div class="loss-title">业务排除<b>{fmt_int(q["excluded_rows"])}</b>行 · 不计入就诊量</div><div class="loss-detail">{_e(excluded_detail)}</div></div></div>'
        f'</div></div>'
        f'<div class="quality-right"><div class="subhead"><h3>硬规则拦截构成</h3><span>合计 {fmt_int(q["rejected_rows"])} 行 · 占原始 {q["reject_rate_pct"]:.2f}%</span></div>'
        f'<div class="reject-list">{reject_html}</div></div></div>'
        f'<div class="soft-panel"><span class="soft-title">软质量处理 · 不丢弃就诊量</span>{soft_html}</div>'
        f'<div class="check-row"><span class="soft-title">对账不变量</span>{checks_html}</div>'
    )


def _render_detail_table(data: dict[str, Any]) -> str:
    departments = data["departments"]
    k = data["kpis"]
    max_visits = max(d["visits"] for d in departments)
    rows = []
    for d in departments:
        rank = d["dept_rank"]
        rank_cls = f"rank top{rank}" if rank <= 3 else "rank"
        mini_w = d["visits"] / max_visits * 100.0
        rows.append(
            f'<tr><td><span class="{rank_cls}">{rank:02d}</span></td>'
            f'<td><span class="dept-name">{_e(d["department"])}</span></td>'
            f'<td class="num"><span class="visit-cell"><span class="visit-mini"><i style="width:{mini_w:.2f}%"></i></span><b>{fmt_int(d["visits"])}</b></span></td>'
            f'<td class="num"><span class="share">{d["share_pct"]:.2f}%</span></td>'
            f'<td class="num">{fmt_money(d["avg_fee_cents"])}</td>'
            f'<td class="num">{fmt_money(d["total_fee_cents"])}</td>'
            f'<td><span class="peak-month">{_month_label(d["peak_month"])}</span><span class="peak-note">峰值 {fmt_int(d["peak_month_visits"])} 人次</span></td></tr>'
        )
    total_visits = k["total_visits"]
    footer = (
        f'<tr><td colspan="2">合计 · {k["departments_with_visits"]} 个科室</td>'
        f'<td class="num">{fmt_int(total_visits)}</td><td class="num"><span class="share">100.00%</span></td>'
        f'<td class="num">{fmt_money(k["avg_fee_cents"])}</td><td class="num">{fmt_money(k["total_fee_cents"])}</td>'
        f'<td><span class="peak-month">{_month_label(k["peak_month"])}</span><span class="peak-note">全年峰值 {fmt_int(k["peak_month_visits"])} 人次</span></td></tr>'
    )
    return (
        '<div class="table-scroll"><table class="detail" aria-label="科室运营明细">'
        '<thead><tr><th>排名</th><th>科室</th><th class="num">完成就诊量</th><th class="num">份额</th>'
        '<th class="num">次均费用</th><th class="num">费用合计</th><th>峰值月份</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody><tfoot>{footer}</tfoot></table></div>'
    )


def render_html(data: dict[str, Any]) -> str:
    css = (_ASSET_DIR / "dashboard.css").read_text(encoding="utf-8")
    run = data["run"]
    quality = data["quality"]
    k = data["kpis"]
    departments = data["departments"]
    monthly = data["monthly"]
    hourly = data["hourly"]
    generated_display = str(run["finished_at"]).replace("T", " ")
    if len(generated_display) >= 19:
        generated_display = generated_display[:19]
    seed = run["seed"] if run["seed"] is not None else "—"

    peak_hour = max(hourly, key=lambda h: h["visits"])
    morning_share = sum(h["share_pct"] for h in hourly if 8 <= h["hour"] <= 11)
    busiest = departments[0]
    top3_share = sum(d["share_pct"] for d in departments[:3])
    most_common_age = max(data["age_groups"], key=lambda g: g["visits"])

    kpi_html = _render_kpis(data)
    dept_svg = _svg_department_bars(departments)
    monthly_svg = _svg_monthly_trend(monthly)
    monthly_foot = _render_monthly_foot(monthly)
    heatmap_svg = _svg_heatmap(data)
    hourly_svg = _svg_hourly(hourly)
    hourly_note = (
        f'<span class="dot-amber"></span>峰值时段 <b>{peak_hour["hour"]:02d}:00–{(peak_hour["hour"] + 1) % 24:02d}:00</b> · {fmt_int(peak_hour["visits"])} 人次（占 {peak_hour["share_pct"]:.2f}%）'
        f'&nbsp;&nbsp;·&nbsp;&nbsp;上午 08–11 时合计占 <b>{morning_share:.2f}%</b>'
    )
    age_html = _render_age(data)
    quality_html = _render_quality(data)
    table_html = _render_detail_table(data)

    logo_svg = (
        '<svg width="34" height="34" viewBox="0 0 34 34" fill="none" aria-hidden="true">'
        '<path d="M2 18h7l3-8 5.6 16 3.4-8h11" stroke="#ffffff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>'
        '<circle cx="26.5" cy="8" r="2.2" fill="#ccfbf1"/></svg>'
    )
    footer_logo = logo_svg.replace('width="34" height="34"', 'width="22" height="22"')

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MedFlow Insight · 医疗大数据临床分析看板</title>
<style>
{css}
</style>
</head>
<body>
<header class="hero">
  <div class="wrap">
    <div class="brand-row">
      <div class="brand-mark">{logo_svg}</div>
      <div class="brand-text">
        <div class="eyebrow">MEDFLOW INSIGHT · CLINICAL ANALYTICS</div>
        <h1>医疗大数据临床分析看板</h1>
      </div>
      <div class="hero-badges">
        <span class="hero-badge"><span class="dot"></span>合成数据 · 教学实训</span>
        <span class="hero-badge">题号 04 · 科室就诊量分析</span>
      </div>
    </div>
    <div class="hero-meta">
      <span>{_icon("calendar", 14)}观察窗 <b>2025-01-01 至 2025-12-31</b></span>
      <span>{_icon("activity", 14)}口径 <b>完成就诊 · 按 visit_id 去重</b></span>
      <span>{_icon("shield", 14)}数据源 <b>MedFlow Synth v1 · seed {_e(seed)}</b></span>
      <span>{_icon("clock", 14)}数仓构建 <b>{_e(generated_display)}</b></span>
    </div>
  </div>
</header>

<main class="wrap main">
  <section class="kpi-grid" aria-label="关键指标">{kpi_html}</section>

  <section class="row two" aria-label="核心就诊量分析">
    <article class="card">
      <div class="card-head">
        <div class="card-title-wrap">
          <span class="title-icon">{_icon("bar", 21)}</span>
          <div><h2>科室就诊量排行</h2><div class="card-sub">按已完成就诊人次降序 · 共 {len(departments)} 个临床科室</div></div>
        </div>
        <span class="pill">核心指标 · 验收口径</span>
      </div>
      {dept_svg}
    </article>
    <article class="card">
      <div class="card-head">
        <div class="card-title-wrap">
          <span class="title-icon blue">{_icon("trend", 21)}</span>
          <div><h2>月度就诊趋势</h2><div class="card-sub">2025 年逐月完成就诊人次 · 冬春高位、夏季回落</div></div>
        </div>
        <span class="pill blue">趋势</span>
      </div>
      {monthly_svg}
      {monthly_foot}
    </article>
  </section>

  <section class="row" aria-label="科室月份热力分析">
    <article class="card heatmap-card">
      <div class="card-head">
        <div class="card-title-wrap">
          <span class="title-icon">{_icon("grid", 21)}</span>
          <div><h2>科室 × 月份 就诊量热力图</h2><div class="card-sub">每格为该科室当月完成就诊人次；颜色越深表示量越高，可定位季节性高峰</div></div>
        </div>
        <div class="heat-legend"><span>较低</span><span class="heat-scale"></span><span>较高</span></div>
      </div>
      {heatmap_svg}
    </article>
  </section>

  <section class="row two-rev" aria-label="就诊节律与人群结构">
    <article class="card">
      <div class="card-head">
        <div class="card-title-wrap">
          <span class="title-icon amber">{_icon("clock", 21)}</span>
          <div><h2>全天就诊节律</h2><div class="card-sub">完成就诊人次按就诊时间小时分布 · 00–23 时</div></div>
        </div>
        <span class="pill amber">高峰 {peak_hour["hour"]:02d}:00</span>
      </div>
      {hourly_svg}
      <div class="chart-footnote">{hourly_note}</div>
    </article>
    <article class="card">
      <div class="card-head">
        <div class="card-title-wrap">
          <span class="title-icon">{_icon("users", 21)}</span>
          <div><h2>就诊人群结构</h2><div class="card-sub">完成就诊人次按年龄段分布 · 附性别与医保类型构成</div></div>
        </div>
        <span class="pill">结构</span>
      </div>
      <div class="age-list">{age_html.split('<div class="mini-composition">')[0]}</div>
      <div class="mini-composition">{age_html.split('<div class="mini-composition">')[1]}
      <div class="chart-footnote" style="flex-basis:100%;margin-top:2px"><span class="dot-teal"></span>占比最高人群：<b>{_e(most_common_age["age_group"])}</b> · {most_common_age["share_pct"]:.2f}%</div>
    </article>
  </section>

  <section class="row" aria-label="数据治理账本">
    <article class="card quality-card">
      <div class="card-head">
        <div class="card-title-wrap">
          <span class="title-icon amber">{_icon("shield", 21)}</span>
          <div><h2>数据治理账本</h2><div class="card-sub">从 {fmt_int(quality["raw_rows"])} 行合成原始记录到可信就诊量 · 硬规则隔离、软质量归入未知、四条不变量对账</div></div>
        </div>
        <span class="pill amber">可审计 · 可复跑</span>
      </div>
      {quality_html}
    </article>
  </section>

  <section class="row" aria-label="科室运营明细">
    <article class="card table-card">
      <div class="card-head">
        <div class="card-title-wrap">
          <span class="title-icon blue">{_icon("list", 21)}</span>
          <div><h2>科室运营明细</h2><div class="card-sub">完成就诊量、份额、费用与季节峰值 · 金额为合成费用，仅作分析演示</div></div>
        </div>
        <span class="pill">TOP1 · {_e(busiest["department"])} {busiest["share_pct"]:.2f}%</span>
      </div>
      {table_html}
      <div class="table-note">口径说明：就诊量 = status='已完成' 且通过硬规则 E01–E06、按 visit_id 保留最早有效记录的去重就诊数；已取消、退号、未到诊不计入就诊量与费用。TOP3 科室合计份额 {top3_share:.2f}%。</div>
    </article>
  </section>
</main>

<div class="wrap">
  <footer class="footer">
    <div class="footer-top">
      <div class="footer-brand"><span class="brand-mark">{footer_logo}</span>MedFlow Insight <small>临床分析系统 · 题号 04</small></div>
      <span class="footer-version">v{_e(data["version"])} · 离线自包含 HTML / SVG · 无外部资源</span>
    </div>
    <div class="footer-rule"></div>
    <p><b>指标口径</b>　就诊量仅统计通过技术清洗、按 visit_id 去重且 status='已完成' 的就诊记录；已取消、退号、未到诊保留于事实表用于审计但不计入就诊量与费用。软质量字段（年龄、性别、医保类型）异常时归入“未知”，不丢弃就诊量。</p>
    <p class="warn"><b>数据声明</b>　全部 {fmt_int(quality["raw_rows"])} 行记录由 MedFlow Synth v1（seed {_e(seed)}）确定性合成，不含任何真实患者信息；费用、科室权重与季节模式均为教学参数，不可用于真实临床决策、疾病流行推断或医院绩效评价。</p>
    <p><b>可复核性</b>　同一数据可由 `python -m medflow all` 重建；数仓保留 fact_visit、quarantine_visit、etl_run 与 9 个 mart_* 集市；运行指标见 artifacts/evidence/run_metrics.json。</p>
  </footer>
  <div class="page-foot">
    <span>MedFlow Insight · 江西水利电力大学 大数据综合实训 · 题号 04 基于医疗大数据的临床分析系统</span>
    <span>合成数据教学项目 · 非真实临床数据 · 看板生成于 {_e(generated_display)}</span>
  </div>
</div>
</body>
</html>
"""


def build_dashboard(
    db_path: str | Path = "build/medflow.sqlite3",
    out_path: str | Path = "artifacts/dashboard/index.html",
    echo: bool = True,
) -> dict[str, Any]:
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(f"找不到数仓文件: {db_path}，请先运行 python -m medflow etl")
    data = load_dashboard_data(db_path)
    text = render_html(data)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8", newline="\n")
    result = {
        "dashboard": str(out_path),
        "bytes": out_path.stat().st_size,
        "departments": len(data["departments"]),
        "months": len(data["monthly"]),
        "completed_visits": data["kpis"]["total_visits"],
    }
    if echo:
        print(f"[看板] 已生成 {out_path}（{result['bytes']:,} 字节，含 {result['departments']} 个科室 × {result['months']} 个月）")
    return result


if __name__ == "__main__":  # pragma: no cover
    build_dashboard()
