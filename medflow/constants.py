"""领域常量：科室画像、合成规则参数与清洗口径的唯一事实来源。

修改本文件中的业务口径前，请同步更新详细设计文档与黄金样例测试。
"""

from __future__ import annotations

from datetime import date, timedelta

__version__ = "1.0.0"
GENERATOR_VERSION = "medflow-synth-v1"

OBS_START = date(2025, 1, 1)
OBS_END = date(2025, 12, 31)
OBS_WINDOW_LABEL = "2025-01-01 至 2025-12-31"
DEFAULT_SEED = 20251012
DEFAULT_ROWS = 1_000_000

# (科室, 基础权重, 月度季节因子(None 表示全年 1.0), 年龄均值, 年龄标准差, 年龄下限, 年龄上限,
#  次均费用均值, 费用标准差, 女性比例, 合成诊断编码列表)
DEPARTMENT_PROFILES: dict[str, dict] = {
    "心血管内科": {
        "weight": 0.105,
        "season": (1.22, 1.16, 1.06, 0.98, 0.92, 0.86, 0.88, 0.92, 0.98, 1.04, 1.12, 1.22),
        "age_mean": 62, "age_sd": 10, "age_min": 18, "age_max": 92,
        "fee_mean": 380, "fee_sd": 90, "female_ratio": 0.50,
        "diagnoses": ("I10", "I20.0", "I25.1", "I48.9"),
    },
    "呼吸内科": {
        "weight": 0.115,
        "season": (1.42, 1.30, 1.12, 0.94, 0.84, 0.74, 0.72, 0.80, 0.90, 1.02, 1.18, 1.38),
        "age_mean": 46, "age_sd": 18, "age_min": 15, "age_max": 95,
        "fee_mean": 265, "fee_sd": 70, "female_ratio": 0.49,
        "diagnoses": ("J06.9", "J18.9", "J44.9", "J45.9"),
    },
    "消化内科": {
        "weight": 0.095, "season": None,
        "age_mean": 43, "age_sd": 15, "age_min": 15, "age_max": 92,
        "fee_mean": 315, "fee_sd": 80, "female_ratio": 0.50,
        "diagnoses": ("K29.5", "K21.9", "K52.9", "K58.9"),
    },
    "内分泌科": {
        "weight": 0.075, "season": None,
        "age_mean": 51, "age_sd": 14, "age_min": 15, "age_max": 92,
        "fee_mean": 235, "fee_sd": 60, "female_ratio": 0.55,
        "diagnoses": ("E11.9", "E03.9", "E66.9", "E78.5"),
    },
    "神经内科": {
        "weight": 0.080, "season": None,
        "age_mean": 58, "age_sd": 15, "age_min": 15, "age_max": 95,
        "fee_mean": 355, "fee_sd": 85, "female_ratio": 0.51,
        "diagnoses": ("G43.9", "I63.9", "G40.9", "G47.0"),
    },
    "普通外科": {
        "weight": 0.070, "season": None,
        "age_mean": 46, "age_sd": 16, "age_min": 15, "age_max": 92,
        "fee_mean": 640, "fee_sd": 160, "female_ratio": 0.48,
        "diagnoses": ("K35.8", "K40.9", "K80.2", "K81.9"),
    },
    "骨科": {
        "weight": 0.085,
        "season": (1.10, 1.06, 1.00, 0.96, 0.94, 0.92, 0.92, 0.94, 0.98, 1.02, 1.08, 1.16),
        "age_mean": 48, "age_sd": 18, "age_min": 15, "age_max": 95,
        "fee_mean": 520, "fee_sd": 130, "female_ratio": 0.49,
        "diagnoses": ("M54.5", "S93.4", "M17.9", "M75.1"),
    },
    "儿科": {
        "weight": 0.100,
        "season": (1.32, 1.24, 1.08, 0.96, 0.90, 0.80, 0.78, 0.86, 1.00, 1.06, 1.16, 1.32),
        "age_mean": 6, "age_sd": 4, "age_min": 0, "age_max": 14,
        "fee_mean": 185, "fee_sd": 45, "female_ratio": 0.46,
        "diagnoses": ("J06.9", "J20.9", "K59.0", "R50.9"),
    },
    "妇产科": {
        "weight": 0.080, "season": None,
        "age_mean": 30, "age_sd": 6, "age_min": 18, "age_max": 52,
        "fee_mean": 365, "fee_sd": 90, "female_ratio": 0.995,
        "diagnoses": ("N76.0", "N94.6", "O26.9", "Z34.9"),
    },
    "眼科": {
        "weight": 0.065,
        "season": (0.88, 0.90, 0.96, 1.00, 1.08, 1.18, 1.24, 1.20, 1.08, 0.98, 0.92, 0.88),
        "age_mean": 45, "age_sd": 20, "age_min": 15, "age_max": 95,
        "fee_mean": 225, "fee_sd": 60, "female_ratio": 0.52,
        "diagnoses": ("H10.9", "H25.9", "H52.1", "H04.1"),
    },
    "耳鼻喉科": {
        "weight": 0.060,
        "season": (1.18, 1.12, 1.04, 0.96, 0.92, 0.86, 0.86, 0.90, 0.98, 1.02, 1.10, 1.20),
        "age_mean": 36, "age_sd": 18, "age_min": 15, "age_max": 92,
        "fee_mean": 210, "fee_sd": 55, "female_ratio": 0.51,
        "diagnoses": ("J02.9", "J31.0", "H66.9", "J30.4"),
    },
    "皮肤科": {
        "weight": 0.070,
        "season": (0.86, 0.86, 0.92, 1.00, 1.12, 1.26, 1.34, 1.30, 1.10, 0.96, 0.90, 0.86),
        "age_mean": 35, "age_sd": 16, "age_min": 15, "age_max": 92,
        "fee_mean": 165, "fee_sd": 45, "female_ratio": 0.53,
        "diagnoses": ("L20.9", "L30.9", "L50.9", "L70.0"),
    },
}

DEPARTMENTS: tuple[str, ...] = tuple(DEPARTMENT_PROFILES.keys())

# 明确、有限的同义科室别名（仅做名称归一，不做跨专科推断）。
DEPARTMENT_ALIASES: dict[str, str] = {
    "心内科": "心血管内科",
    "呼吸科": "呼吸内科",
    "消化科": "消化内科",
    "内分泌": "内分泌科",
    "神内科": "神经内科",
    "普外科": "普通外科",
    "骨外科": "骨科",
    "小儿科": "儿科",
    "妇产科门诊": "妇产科",
    "眼科门诊": "眼科",
    "耳鼻咽喉科": "耳鼻喉科",
    "皮肤科门诊": "皮肤科",
}

VISIT_TYPES: tuple[str, ...] = ("门诊", "急诊", "互联网复诊")
VISIT_STATUSES: tuple[str, ...] = ("已完成", "已取消", "退号", "未到诊")
COMPLETED_STATUS = "已完成"
EXCLUDED_STATUSES: tuple[str, ...] = ("已取消", "退号", "未到诊")

GENDERS: tuple[str, ...] = ("男", "女")
INSURANCE_TYPES: tuple[str, ...] = ("城镇职工", "城乡居民", "自费", "商业保险")
UNKNOWN_LABEL = "未知"
UNKNOWN_DIAGNOSIS = "未分类"

MAX_FEE_YUAN = 100_000
MAX_AGE = 120

# 年龄段按左闭右开处理；未知年龄单独成组，便于质量审计。
AGE_GROUPS: tuple[tuple[str, int, int], ...] = (
    ("少年儿童（0–14岁）", 0, 15),
    ("青年（15–34岁）", 15, 35),
    ("中年（35–59岁）", 35, 60),
    ("老年（≥60岁）", 60, MAX_AGE + 1),
)
AGE_GROUP_UNKNOWN = "年龄未知"
AGE_GROUP_ORDER: tuple[str, ...] = tuple(g[0] for g in AGE_GROUPS) + (AGE_GROUP_UNKNOWN,)

# 清洗拒绝码（稳定接口，报告/测试/看板均引用）。
REJECT_LABELS: dict[str, str] = {
    "E01": "必填字段缺失",
    "E02": "科室无法映射",
    "E03": "日期非法或超出观察窗",
    "E04": "时间格式非法",
    "E05": "就诊类型或状态不在枚举内",
    "E06": "费用非法或越界",
    "E07": "重复就诊号（保留最早有效记录）",
}
REJECT_ORDER: tuple[str, ...] = tuple(REJECT_LABELS.keys())

RAW_HEADER: tuple[str, ...] = (
    "visit_id",
    "patient_id",
    "department",
    "visit_date",
    "visit_time",
    "visit_type",
    "status",
    "age",
    "gender",
    "insurance_type",
    "diagnosis_code",
    "fee",
)

MONTH_LABELS: tuple[str, ...] = tuple(f"{m}月" for m in range(1, 13))


def month_index(iso_date: str) -> int:
    """返回 1–12 的月份序号（仅用于已校验的 ISO 日期）。"""

    return int(iso_date[5:7])


def observation_days() -> list[date]:
    days: list[date] = []
    cursor = OBS_START
    while cursor <= OBS_END:
        days.append(cursor)
        cursor += timedelta(days=1)
    return days

