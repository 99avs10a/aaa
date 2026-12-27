"""就诊记录技术清洗：校验 → 归一 → 隔离 → 按 visit_id 保留最早有效记录。

规则优先级（一条记录只会命中第一个硬拒绝原因）：
  E01 必填字段缺失 → E02 科室无法映射 → E03 日期非法/越界 → E04 时间非法
  → E05 类型/状态枚举非法 → E06 费用非法 → E07 重复就诊号。

软质量问题（年龄/性别/医保类型缺失或非法）不丢弃就诊记录，而是归入“未知”组，
同时在 ETL 账本中计数，避免因人口学字段质量降低科室就诊量口径的完整性。
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import NamedTuple

from .constants import (
    AGE_GROUP_UNKNOWN,
    AGE_GROUPS,
    COMPLETED_STATUS,
    DEPARTMENT_ALIASES,
    DEPARTMENT_PROFILES,
    GENDERS,
    INSURANCE_TYPES,
    MAX_AGE,
    MAX_FEE_YUAN,
    OBS_END,
    OBS_START,
    RAW_HEADER,
    UNKNOWN_DIAGNOSIS,
    UNKNOWN_LABEL,
    VISIT_STATUSES,
    VISIT_TYPES,
)

REQUIRED_FIELDS: tuple[tuple[int, str], ...] = (
    (0, "visit_id"),
    (1, "patient_id"),
    (2, "department"),
    (3, "visit_date"),
    (4, "visit_time"),
    (5, "visit_type"),
    (6, "status"),
    (11, "fee"),
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")
_WHITESPACE_RE = re.compile(r"\s+")
_MAX_FEE_DECIMAL = Decimal(MAX_FEE_YUAN)


class CleanedVisit(NamedTuple):
    visit_id: str
    patient_id: str
    department: str
    visit_date: str
    visit_time: str
    visit_type: str
    status: str
    age: int | None
    age_group: str
    gender: str
    insurance_type: str
    diagnosis_code: str
    fee_cents: int
    source_row: int
    is_completed: int


class CleanOutcome(NamedTuple):
    record: CleanedVisit | None
    reject_code: str | None
    reject_detail: str
    dept_normalized: bool = False
    age_missing: bool = False
    age_invalid: bool = False
    gender_missing: bool = False
    gender_invalid: bool = False
    insurance_missing: bool = False
    insurance_invalid: bool = False
    diagnosis_fallback: bool = False


def _reject(code: str, detail: str) -> CleanOutcome:
    return CleanOutcome(None, code, detail)


def normalize_department(raw: str) -> str | None:
    """去除所有 Unicode 空白后匹配规范科室名或受限别名表。"""

    compact = _WHITESPACE_RE.sub("", raw)
    if compact in DEPARTMENT_PROFILES:
        return compact
    return DEPARTMENT_ALIASES.get(compact)


def age_to_group(age: int | None) -> str:
    if age is None:
        return AGE_GROUP_UNKNOWN
    for label, lower, upper in AGE_GROUPS:
        if lower <= age < upper:
            return label
    return AGE_GROUP_UNKNOWN


def _parse_date(raw: str) -> tuple[str | None, str]:
    if not _DATE_RE.fullmatch(raw):
        return None, f"日期格式非法: {raw!r}"
    try:
        parsed: date = datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None, f"不存在的日历日期: {raw!r}"
    if parsed < OBS_START or parsed > OBS_END:
        return None, f"日期超出观察窗 {OBS_START}..{OBS_END}: {raw}"
    return parsed.isoformat(), ""


def _parse_time(raw: str) -> tuple[str | None, str]:
    match = _TIME_RE.fullmatch(raw)
    if not match:
        return None, f"时间格式非法: {raw!r}"
    hour, minute, second = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None, f"时间超出范围: {raw!r}"
    return f"{hour:02d}:{minute:02d}:{second:02d}", ""


class VisitCleaner:
    """有状态的流式清洗器；仅保存已接受 visit_id → 首次有效行号。"""

    def __init__(self) -> None:
        self._first_valid_row: dict[str, int] = {}

    def clean(self, raw: list[str], source_row: int = 2) -> CleanOutcome:
        if len(raw) != len(RAW_HEADER):
            return _reject("E01", f"列数异常: 期望 {len(RAW_HEADER)} 列，实际 {len(raw)} 列")

        # E01 必填字段缺失（空字符串或纯空白）
        missing = [name for idx, name in REQUIRED_FIELDS if raw[idx].strip() == ""]
        if missing:
            return _reject("E01", "缺失必填字段: " + ",".join(missing))

        # E02 科室映射
        raw_department = raw[2]
        department = normalize_department(raw_department)
        if department is None:
            return _reject("E02", f"科室无法映射: {raw_department.strip()!r}")
        dept_normalized = raw_department != department

        # E03 日期
        visit_date, date_error = _parse_date(raw[3].strip())
        if visit_date is None:
            return _reject("E03", date_error)

        # E04 时间
        visit_time, time_error = _parse_time(raw[4].strip())
        if visit_time is None:
            return _reject("E04", time_error)

        # E05 枚举
        visit_type = raw[5].strip()
        status = raw[6].strip()
        if visit_type not in VISIT_TYPES:
            return _reject("E05", f"未知就诊类型: {visit_type!r}")
        if status not in VISIT_STATUSES:
            return _reject("E05", f"未知就诊状态: {status!r}")

        # E06 费用：必须为有限十进制数、[0, 100000] 元，四舍五入到分后以整数分存储
        fee_raw = raw[11].strip()
        try:
            fee_decimal = Decimal(fee_raw)
            if not fee_decimal.is_finite():
                raise InvalidOperation
            if fee_decimal < 0 or fee_decimal > _MAX_FEE_DECIMAL:
                return _reject("E06", f"费用超出允许范围 [0,{MAX_FEE_YUAN}]: {fee_raw}")
            fee_cents = int((fee_decimal * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        except (InvalidOperation, ValueError):
            return _reject("E06", f"费用不是合法十进制数: {fee_raw!r}")

        visit_id = raw[0].strip().upper()
        # E07 重复就诊号：仅对已通过全部硬校验的记录占用唯一键
        first_row = self._first_valid_row.get(visit_id)
        if first_row is not None:
            return _reject("E07", f"重复就诊号 {visit_id}，首次有效记录位于第 {first_row} 行")
        self._first_valid_row[visit_id] = source_row

        # ---- 软质量字段：不丢弃记录，按规范归入未知 ----
        age_missing = age_invalid = False
        age_value: int | None = None
        age_raw = raw[7].strip()
        if age_raw == "":
            age_missing = True
        else:
            try:
                if not re.fullmatch(r"[+-]?\d+", age_raw):
                    raise ValueError
                parsed_age = int(age_raw)
                if 0 <= parsed_age <= MAX_AGE:
                    age_value = parsed_age
                else:
                    age_invalid = True
            except ValueError:
                age_invalid = True

        gender_missing = gender_invalid = False
        gender_raw = raw[8].strip()
        if gender_raw in GENDERS:
            gender = gender_raw
        elif gender_raw == "":
            gender_missing = True
            gender = UNKNOWN_LABEL
        else:
            gender_invalid = True
            gender = UNKNOWN_LABEL

        insurance_missing = insurance_invalid = False
        insurance_raw = raw[9].strip()
        if insurance_raw in INSURANCE_TYPES:
            insurance_type = insurance_raw
        elif insurance_raw == "":
            insurance_missing = True
            insurance_type = UNKNOWN_LABEL
        else:
            insurance_invalid = True
            insurance_type = UNKNOWN_LABEL

        diagnosis_raw = raw[10].strip().upper()
        diagnosis_fallback = False
        if diagnosis_raw == "" or len(diagnosis_raw) > 16 or not re.fullmatch(r"[A-Z0-9.]+", diagnosis_raw):
            diagnosis_fallback = True
            diagnosis_code = UNKNOWN_DIAGNOSIS
        else:
            diagnosis_code = diagnosis_raw

        record = CleanedVisit(
            visit_id=visit_id,
            patient_id=raw[1].strip().upper(),
            department=department,
            visit_date=visit_date,
            visit_time=visit_time,
            visit_type=visit_type,
            status=status,
            age=age_value,
            age_group=age_to_group(age_value),
            gender=gender,
            insurance_type=insurance_type,
            diagnosis_code=diagnosis_code,
            fee_cents=fee_cents,
            source_row=source_row,
            is_completed=1 if status == COMPLETED_STATUS else 0,
        )
        return CleanOutcome(
            record=record,
            reject_code=None,
            reject_detail="",
            dept_normalized=dept_normalized,
            age_missing=age_missing,
            age_invalid=age_invalid,
            gender_missing=gender_missing,
            gender_invalid=gender_invalid,
            insurance_missing=insurance_missing,
            insurance_invalid=insurance_invalid,
            diagnosis_fallback=diagnosis_fallback,
        )


def clean_rows(rows: list[list[str]], start_row: int = 2) -> tuple[list[CleanedVisit], list[tuple[int, str, str, str]]]:
    """测试/小样本便捷函数：返回（有效记录，隔离记录）。"""

    cleaner = VisitCleaner()
    cleaned: list[CleanedVisit] = []
    rejected: list[tuple[int, str, str, str]] = []
    for offset, raw in enumerate(rows):
        outcome = cleaner.clean(raw, start_row + offset)
        if outcome.record is not None:
            cleaned.append(outcome.record)
        else:
            rejected.append((start_row + offset, raw[0] if raw else "", outcome.reject_code or "E01", outcome.reject_detail))
    return cleaned, rejected


def normalize_name_counter(raw_names: list[str]) -> Counter[str]:
    """辅助统计（供实验脚本使用）。"""

    counter: Counter[str] = Counter()
    for name in raw_names:
        mapped = normalize_department(name)
        counter[mapped or "<UNMAPPED>"] += 1
    return counter

