"""独立参考实现（仅用于测试对账）。

刻意不导入 medflow 的 cleaning / pipeline / analytics。规则依据《详细设计文档》独立重写，
用于发现生产实现与规格的偏离；它只做统计所需的最小校验，不写数据库、不生成集市。
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

COLUMNS = [
    "visit_id", "patient_id", "department", "visit_date", "visit_time", "visit_type",
    "status", "age", "gender", "insurance_type", "diagnosis_code", "fee",
]
DEPTS = {
    "心血管内科", "呼吸内科", "消化内科", "内分泌科", "神经内科", "普通外科",
    "骨科", "儿科", "妇产科", "眼科", "耳鼻喉科", "皮肤科",
}
ALIASES = {
    "心内科": "心血管内科", "呼吸科": "呼吸内科", "消化科": "消化内科", "内分泌": "内分泌科",
    "神内科": "神经内科", "普外科": "普通外科", "骨外科": "骨科", "小儿科": "儿科",
    "妇产科门诊": "妇产科", "眼科门诊": "眼科", "耳鼻咽喉科": "耳鼻喉科", "皮肤科门诊": "皮肤科",
}
TYPES = {"门诊", "急诊", "互联网复诊"}
STATUSES = {"已完成", "已取消", "退号", "未到诊"}
START, END = date(2025, 1, 1), date(2025, 12, 31)


def aggregate_reference(csv_path: str) -> dict:
    reject = Counter()
    dept_completed = Counter()
    status_counts = Counter()
    clean_total = completed_total = raw_total = 0
    seen: set[str] = set()
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        assert header == COLUMNS, header
        for fields in reader:
            raw_total += 1
            if len(fields) != 12:
                reject["E01"] += 1
                continue
            vid = fields[0].strip().upper()
            if any(fields[i].strip() == "" for i in (0, 1, 2, 3, 4, 5, 6, 11)):
                reject["E01"] += 1
                continue
            compact = re.sub(r"\s+", "", fields[2])
            dept = compact if compact in DEPTS else ALIASES.get(compact)
            if dept is None:
                reject["E02"] += 1
                continue
            ds = fields[3].strip()
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", ds):
                reject["E03"] += 1
                continue
            try:
                d = datetime.strptime(ds, "%Y-%m-%d").date()
            except ValueError:
                reject["E03"] += 1
                continue
            if not (START <= d <= END):
                reject["E03"] += 1
                continue
            tm = re.fullmatch(r"(\d{2}):(\d{2})(?::(\d{2}))?", fields[4].strip())
            if not tm or int(tm.group(1)) > 23 or int(tm.group(2)) > 59 or int(tm.group(3) or 0) > 59:
                reject["E04"] += 1
                continue
            visit_type, status = fields[5].strip(), fields[6].strip()
            if visit_type not in TYPES or status not in STATUSES:
                reject["E05"] += 1
                continue
            try:
                amount = Decimal(fields[11].strip())
                if not amount.is_finite() or amount < 0 or amount > Decimal("100000"):
                    raise InvalidOperation
                cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            except (InvalidOperation, ValueError):
                reject["E06"] += 1
                continue
            assert cents >= 0
            if vid in seen:
                reject["E07"] += 1
                continue
            seen.add(vid)
            clean_total += 1
            status_counts[status] += 1
            if status == "已完成":
                completed_total += 1
                dept_completed[dept] += 1
    return {
        "raw_rows": raw_total,
        "clean_rows": clean_total,
        "rejected_rows": raw_total - clean_total,
        "completed_rows": completed_total,
        "excluded_rows": clean_total - completed_total,
        "dept_visits": dict(dept_completed),
        "reject_counts": dict(reject),
        "status_counts": dict(status_counts),
    }

