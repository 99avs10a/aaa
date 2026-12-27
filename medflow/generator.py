"""MedFlow Synth v1：确定性、完全合成的门急诊记录生成器。

设计目标：
1. 同一 seed / rows / 版本 → 字节级一致的 CSV（SHA-256 可复核）。
2. 就诊量由科室基础权重、月度季节因子、星期效应和总体季节效应共同决定。
3. 按固定概率注入可数的数据质量问题，且不包含任何真实个人信息。
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import random
from collections import Counter
from pathlib import Path
from typing import Iterable

from .constants import (
    AGE_GROUPS,
    DEFAULT_ROWS,
    DEFAULT_SEED,
    DEPARTMENT_ALIASES,
    DEPARTMENT_PROFILES,
    DEPARTMENTS,
    GENERATOR_VERSION,
    INSURANCE_TYPES,
    MAX_FEE_YUAN,
    OBS_END,
    OBS_START,
    RAW_HEADER,
    VISIT_STATUSES,
    VISIT_TYPES,
    month_index,
    observation_days,
)

# 总体月份因子（冬春就诊偏多，夏季偏少）。
OVERALL_MONTH_FACTOR = (1.08, 1.02, 0.99, 0.97, 0.94, 0.91, 0.92, 0.95, 0.98, 1.00, 1.05, 1.12)
WEEKDAY_FACTOR = (1.12, 1.08, 1.04, 1.00, 0.96, 0.58, 0.48)  # 周一…周日

OUTPATIENT_HOUR_WEIGHTS = {
    7: 0.02, 8: 0.16, 9: 0.22, 10: 0.18, 11: 0.10, 12: 0.02,
    13: 0.03, 14: 0.11, 15: 0.09, 16: 0.05, 17: 0.02,
}
EMERGENCY_HOUR_WEIGHTS = {h: 1.0 for h in range(24)}
INTERNET_HOUR_WEIGHTS = {h: 1.0 for h in range(8, 22)}

ALIASES_BY_CANONICAL: dict[str, list[str]] = {dept: [] for dept in DEPARTMENTS}
for _alias, _canonical in DEPARTMENT_ALIASES.items():
    ALIASES_BY_CANONICAL[_canonical].append(_alias)

ANOMALY_LABELS: dict[str, str] = {
    "inj_duplicate": "整行重复（与上一条有效原始记录相同）",
    "inj_dept_whitespace": "科室名称首尾/内部空白",
    "inj_dept_alias": "科室同义词别名",
    "inj_missing_required": "必填字段缺失",
    "inj_unknown_department": "科室无法映射",
    "inj_invalid_date": "非法日历日期",
    "inj_date_out_of_window": "日期超出观察窗",
    "inj_invalid_time": "非法时间",
    "inj_invalid_visit_type": "非法就诊类型",
    "inj_invalid_status": "非法就诊状态",
    "inj_negative_fee": "负费用",
    "inj_missing_fee": "费用缺失",
    "inj_outlier_fee": "费用越界",
    "inj_missing_age": "年龄缺失",
    "inj_invalid_age": "年龄非法",
    "inj_missing_gender": "性别缺失",
    "inj_invalid_gender": "性别非法",
    "inj_missing_insurance": "医保类型缺失",
    "inj_invalid_insurance": "医保类型非法",
}


def _cumulative(weights: Iterable[float]) -> list[float]:
    total = 0.0
    result: list[float] = []
    for weight in weights:
        total += float(weight)
        result.append(total)
    return result


def _pick(rng: random.Random, cumulative: list[float]) -> int:
    """按累积权重二分定位索引（与 bisect_right 等价的内联实现）。"""

    import bisect

    return bisect.bisect_right(cumulative, rng.random() * cumulative[-1])


def _build_schedules():
    days = observation_days()
    day_weights = []
    for day in days:
        weight = WEEKDAY_FACTOR[day.weekday()] * OVERALL_MONTH_FACTOR[day.month - 1]
        day_weights.append(weight)
    day_cum = _cumulative(day_weights)

    dept_cum_by_month: dict[int, list[float]] = {}
    for month in range(1, 13):
        weights = []
        for dept in DEPARTMENTS:
            profile = DEPARTMENT_PROFILES[dept]
            season = profile["season"]
            weights.append(profile["weight"] * (season[month - 1] if season else 1.0))
        dept_cum_by_month[month] = _cumulative(weights)

    hour_cums: dict[str, list[float]] = {}
    for visit_type, weights in (
        ("门诊", OUTPATIENT_HOUR_WEIGHTS),
        ("急诊", EMERGENCY_HOUR_WEIGHTS),
        ("互联网复诊", INTERNET_HOUR_WEIGHTS),
    ):
        hours = sorted(weights)
        hour_cums[visit_type] = (hours, _cumulative(weights[h] for h in hours))  # type: ignore[assignment]
    return days, day_cum, dept_cum_by_month, hour_cums


DAYS, DAY_CUM, DEPT_CUM_BY_MONTH, HOUR_CUMS = _build_schedules()


def _pick_hour(rng: random.Random, visit_type: str) -> int:
    hours, cumulative = HOUR_CUMS[visit_type]  # type: ignore[misc]
    return hours[_pick(rng, cumulative)]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def generate_raw_visits(
    rows: int = DEFAULT_ROWS,
    seed: int = DEFAULT_SEED,
    out_path: str | os.PathLike[str] = "data/raw/visits_raw.csv",
    overwrite: bool = True,
) -> dict:
    """生成合成原始门急诊记录，返回可写入元数据 JSON 的统计字典。"""

    if rows < 1:
        raise ValueError("rows 必须为正整数")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists() and not overwrite:
        raise FileExistsError(f"输出文件已存在且 overwrite=False: {out_path}")
    tmp_path = out_path.with_name(out_path.name + ".tmp")

    rng = random.Random(seed)
    stats: Counter[str] = Counter()

    dept_list = list(DEPARTMENTS)
    adult_age_min = 15

    with open(tmp_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(RAW_HEADER)
        last_clean: list[str] | None = None

        for i in range(1, rows + 1):
            visit_id = f"V{i:09d}"
            patient_id = f"P{rng.getrandbits(32):08X}"

            day = DAYS[_pick(rng, DAY_CUM)]
            month = day.month
            dept = dept_list[_pick(rng, DEPT_CUM_BY_MONTH[month])]
            profile = DEPARTMENT_PROFILES[dept]

            # 年龄：科室画像高斯分布后截断到合理范围（合成值，非真实人口推断）。
            age = int(round(rng.gauss(profile["age_mean"], profile["age_sd"])))
            age = max(profile["age_min"], min(profile["age_max"], age))

            female_ratio = profile["female_ratio"]
            gender = "女" if rng.random() < female_ratio else "男"

            insurance_draw = rng.random()
            if insurance_draw < 0.42:
                insurance = INSURANCE_TYPES[0]
            elif insurance_draw < 0.82:
                insurance = INSURANCE_TYPES[1]
            elif insurance_draw < 0.97:
                insurance = INSURANCE_TYPES[2]
            else:
                insurance = INSURANCE_TYPES[3]

            diagnosis_code = rng.choice(profile["diagnoses"])

            type_draw = rng.random()
            if type_draw < 0.88:
                visit_type = "门诊"
            elif type_draw < 0.96:
                visit_type = "急诊"
            else:
                visit_type = "互联网复诊"

            status_draw = rng.random()
            if status_draw < 0.94:
                status = "已完成"
            elif status_draw < 0.965:
                status = "已取消"
            elif status_draw < 0.985:
                status = "退号"
            else:
                status = "未到诊"

            hour = _pick_hour(rng, visit_type)
            minute = rng.randrange(60)

            if status == "已完成":
                type_factor = {"门诊": 1.0, "急诊": 1.30, "互联网复诊": 0.55}[visit_type]
                fee_value = max(20.0, rng.gauss(profile["fee_mean"], profile["fee_sd"])) * type_factor
                fee = f"{fee_value:.2f}"
            else:
                fee = "0.00"

            base_raw = [
                visit_id,
                patient_id,
                dept,
                day.isoformat(),
                f"{hour:02d}:{minute:02d}",
                visit_type,
                status,
                str(age),
                gender,
                insurance,
                diagnosis_code,
                fee,
            ]

            # ---- 确定性注入数据质量问题（每行最多进入一个注入分支） ----
            if rng.random() < 0.010 and last_clean is not None:
                raw = list(last_clean)
                stats["inj_duplicate"] += 1
                clean_template = None
            else:
                draw = rng.random()
                raw = list(base_raw)
                clean_template = base_raw

                if draw < 0.012:
                    form = rng.randrange(3)
                    if form == 0:
                        raw[2] = " " + dept + " "
                    elif form == 1:
                        raw[2] = "\u3000" + dept + "\u3000"
                    else:
                        raw[2] = dept[:2] + " " + dept[2:]
                    stats["inj_dept_whitespace"] += 1
                elif draw < 0.020:
                    raw[2] = rng.choice(ALIASES_BY_CANONICAL[dept])
                    stats["inj_dept_alias"] += 1
                elif draw < 0.026:
                    field_idx = rng.choice([0, 1, 2, 3, 4, 5, 6, 11])
                    raw[field_idx] = ""
                    stats["inj_missing_required"] += 1
                    clean_template = None
                elif draw < 0.028:
                    raw[2] = rng.choice(["待分配", "测试科室", "其他"])
                    stats["inj_unknown_department"] += 1
                    clean_template = None
                elif draw < 0.0315:
                    raw[3] = rng.choice(["2025-02-30", "2025-13-01", "2025-04-31", "not-a-date", "2025-00-10"])
                    stats["inj_invalid_date"] += 1
                    clean_template = None
                elif draw < 0.0325:
                    raw[3] = rng.choice(["2024-12-31", "2026-01-01"])
                    stats["inj_date_out_of_window"] += 1
                    clean_template = None
                elif draw < 0.0333:
                    raw[4] = rng.choice(["25:10", "08:75", "8点30", "-1:00"])
                    stats["inj_invalid_time"] += 1
                    clean_template = None
                elif draw < 0.0343:
                    raw[5] = rng.choice(["未知类型", "VIP门诊", "随访"])
                    stats["inj_invalid_visit_type"] += 1
                    clean_template = None
                elif draw < 0.0353:
                    raw[6] = rng.choice(["未知状态", "已归档"])
                    stats["inj_invalid_status"] += 1
                    clean_template = None
                elif draw < 0.0365:
                    raw[11] = f"-{abs(float(fee)):.2f}"
                    stats["inj_negative_fee"] += 1
                    clean_template = None
                elif draw < 0.0373:
                    raw[11] = ""
                    stats["inj_missing_fee"] += 1
                    # 费用为必填数值字段：缺失时按规则优先级归入 E01 必填字段缺失。
                    clean_template = None
                elif draw < 0.0377:
                    raw[11] = f"{MAX_FEE_YUAN + 150000:.2f}"
                    stats["inj_outlier_fee"] += 1
                    clean_template = None
                elif draw < 0.0437:
                    raw[7] = ""
                    stats["inj_missing_age"] += 1
                elif draw < 0.0467:
                    raw[7] = rng.choice(["-3", "150", "abc"])
                    stats["inj_invalid_age"] += 1
                elif draw < 0.0507:
                    raw[8] = ""
                    stats["inj_missing_gender"] += 1
                elif draw < 0.0517:
                    raw[8] = rng.choice(["X", "未录入"])
                    stats["inj_invalid_gender"] += 1
                elif draw < 0.0557:
                    raw[9] = ""
                    stats["inj_missing_insurance"] += 1
                elif draw < 0.0577:
                    raw[9] = rng.choice(["未知险种", "其他医保"])
                    stats["inj_invalid_insurance"] += 1

            writer.writerow(raw)
            if clean_template is not None:
                last_clean = list(raw)
            stats["rows"] += 1

    os.replace(tmp_path, out_path)
    sha256 = _sha256_file(out_path)
    injected = {k: v for k, v in sorted(stats.items()) if k.startswith("inj_")}
    meta = {
        "generator": GENERATOR_VERSION,
        "synthetic_only": True,
        "seed": seed,
        "rows": rows,
        "raw_columns": list(RAW_HEADER),
        "observation_window": [OBS_START.isoformat(), OBS_END.isoformat()],
        "out_file": out_path.name,
        "bytes": out_path.stat().st_size,
        "sha256": sha256,
        "injected_anomalies": injected,
    }
    return meta


def write_metadata(meta: dict, meta_path: str | os.PathLike[str]) -> Path:
    path = Path(meta_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
