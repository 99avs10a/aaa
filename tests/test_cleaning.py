from __future__ import annotations

import csv
import unittest
from pathlib import Path

from medflow.cleaning import VisitCleaner, age_to_group, normalize_department
from medflow.constants import AGE_GROUP_UNKNOWN, RAW_HEADER

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "golden_raw.csv"

EXPECTED_REJECTS = {
    24: "E01", 25: "E01", 26: "E02", 27: "E03", 28: "E03", 29: "E04",
    30: "E05", 31: "E05", 32: "E06", 33: "E06", 34: "E07", 35: "E07", 36: "E01",
}


def base_row(**overrides: str) -> list[str]:
    row = {
        "visit_id": "T0001", "patient_id": "PTEST", "department": "心血管内科",
        "visit_date": "2025-06-15", "visit_time": "09:30", "visit_type": "门诊",
        "status": "已完成", "age": "45", "gender": "女", "insurance_type": "城镇职工",
        "diagnosis_code": "I10", "fee": "380.00",
    }
    row.update(overrides)
    return [row[key] for key in RAW_HEADER]


class GoldenFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with open(FIXTURE, "r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            cls.header = next(reader)
            cls.rows = list(reader)
        cls.cleaner = VisitCleaner()
        cls.outcomes = [(line_no, cls.cleaner.clean(raw, line_no)) for line_no, raw in enumerate(cls.rows, start=2)]

    def test_fixture_shape(self) -> None:
        self.assertEqual(self.header, list(RAW_HEADER))
        self.assertEqual(len(self.rows), 37)
        self.assertTrue(all(len(r) == 12 for r in self.rows), "每行必须恰为 12 列")

    def test_reject_row_numbers_codes_and_counts(self) -> None:
        rejects = {line_no: o.reject_code for line_no, o in self.outcomes if o.record is None}
        self.assertEqual(rejects, EXPECTED_REJECTS)
        self.assertEqual(len(rejects), 13)
        counts = {}
        for code in rejects.values():
            counts[code] = counts.get(code, 0) + 1
        self.assertEqual(counts, {"E01": 3, "E02": 1, "E03": 2, "E04": 1, "E05": 2, "E06": 2, "E07": 2})

    def test_clean_and_completed_totals(self) -> None:
        records = [o.record for _, o in self.outcomes if o.record is not None]
        self.assertEqual(len(records), 24)
        self.assertEqual(sum(r.is_completed for r in records), 20)
        self.assertEqual(len([r for r in records if r.status == "已完成"]), 20)
        self.assertEqual({r.status for r in records if not r.is_completed}, {"已取消", "退号", "未到诊"})
        self.assertEqual(sum(r.fee_cents for r in records if r.is_completed), 625550)

    def test_department_counts_match_hand_expected(self) -> None:
        expected = {}
        with open(ROOT / "tests" / "fixtures" / "expected_department_visits.csv", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                expected[row["department"]] = int(row["visits"])
        actual: dict[str, int] = {}
        for _, o in self.outcomes:
            if o.record is not None and o.record.is_completed:
                actual[o.record.department] = actual.get(o.record.department, 0) + 1
        self.assertEqual(actual, expected)
        self.assertEqual(sum(actual.values()), 20)

    def test_alias_whitespace_and_time_money_normalization(self) -> None:
        by_id = {o.record.visit_id: o for _, o in self.outcomes if o.record is not None}
        g002 = by_id["G002"]
        self.assertEqual(g002.record.department, "呼吸内科")
        self.assertTrue(g002.dept_normalized)
        self.assertEqual(g002.record.visit_time, "09:30:00")
        self.assertEqual(g002.record.fee_cents, 21050)
        self.assertTrue(g002.record.visit_type == "门诊")
        self.assertTrue(by_id["G004"].dept_normalized is False)
        for vid in ("G003", "G014", "G034"):
            self.assertTrue(by_id[vid].dept_normalized, vid)
        self.assertEqual(by_id["G014"].record.department, "心血管内科")
        self.assertEqual(by_id["G034"].record.department, "儿科")
        normalized_rows = [line for line, o in self.outcomes if o.record is not None and o.dept_normalized]
        self.assertEqual(normalized_rows, [3, 4, 15, 38])

    def test_soft_quality_fields_do_not_drop_records(self) -> None:
        by_id = {o.record.visit_id: o for _, o in self.outcomes if o.record is not None}
        g004 = by_id["G004"]
        self.assertTrue(g004.age_missing and g004.gender_missing and g004.insurance_missing)
        self.assertIsNone(g004.record.age)
        self.assertEqual(g004.record.age_group, AGE_GROUP_UNKNOWN)
        self.assertEqual(g004.record.gender, "未知")
        self.assertEqual(g004.record.insurance_type, "未知")
        g005 = by_id["G005"]
        self.assertTrue(g005.age_invalid and g005.gender_invalid and g005.insurance_invalid)
        self.assertIsNone(g005.record.age)
        self.assertEqual(g005.record.age_group, AGE_GROUP_UNKNOWN)
        self.assertEqual(g005.record.gender, "未知")
        self.assertEqual(g005.record.insurance_type, "未知")
        missing = [line for line, o in self.outcomes if o.record is not None and o.age_missing]
        invalid = [line for line, o in self.outcomes if o.record is not None and o.age_invalid]
        self.assertEqual(missing, [5])
        self.assertEqual(invalid, [6])

    def test_first_valid_record_wins_even_if_it_is_not_completed(self) -> None:
        by_id = {o.record.visit_id: (line, o.record) for line, o in self.outcomes if o.record is not None}
        self.assertEqual(by_id["G001"][0], 2)
        g019_line, g019 = by_id["G019"]
        self.assertEqual(g019_line, 20)
        self.assertEqual(g019.status, "已取消")
        self.assertEqual(g019.is_completed, 0)
        rejects = {line: o for line, o in self.outcomes if o.record is None}
        self.assertIn("第 2 行", rejects[34].reject_detail)
        self.assertIn("第 20 行", rejects[35].reject_detail)

    def test_invalid_first_then_valid_same_visit_id(self) -> None:
        rejects = {line: o for line, o in self.outcomes if o.record is None}
        accepted = {line: o.record for line, o in self.outcomes if o.record is not None}
        self.assertEqual(rejects[36].reject_code, "E01")
        self.assertIn(37, accepted)
        self.assertEqual(accepted[37].visit_id, "G033")
        self.assertEqual(accepted[37].department, "皮肤科")
        self.assertEqual(accepted[37].fee_cents, 15000)
        self.assertNotIn(36, accepted)


class BoundaryRuleTests(unittest.TestCase):
    def clean(self, row: list[str], source_row: int = 2):
        return VisitCleaner().clean(row, source_row)

    def test_department_normalization_is_whitelist_only(self) -> None:
        self.assertEqual(normalize_department("心内科"), "心血管内科")
        self.assertEqual(normalize_department("\u3000呼吸 内科\u3000"), "呼吸内科")
        self.assertIsNone(normalize_department("待分配"))
        self.assertIsNone(normalize_department("心血管外科"))
        self.assertIsNone(normalize_department("测试科室"))

    def test_date_boundaries_and_calendar_validation(self) -> None:
        self.assertIsNotNone(self.clean(base_row(visit_date="2025-01-01")).record)
        self.assertIsNotNone(self.clean(base_row(visit_date="2025-12-31")).record)
        self.assertEqual(self.clean(base_row(visit_date="2024-12-31")).reject_code, "E03")
        self.assertEqual(self.clean(base_row(visit_date="2026-01-01")).reject_code, "E03")
        self.assertEqual(self.clean(base_row(visit_date="2025-02-29")).reject_code, "E03")
        self.assertEqual(self.clean(base_row(visit_date="2025/05/01")).reject_code, "E03")
        self.assertEqual(self.clean(base_row(visit_date="2025-5-1")).reject_code, "E03")

    def test_time_boundaries_and_normalization(self) -> None:
        r = self.clean(base_row(visit_time="00:00")).record
        self.assertEqual(r.visit_time, "00:00:00")
        r = self.clean(base_row(visit_time="23:59:59")).record
        self.assertEqual(r.visit_time, "23:59:59")
        for bad in ("24:00", "23:60", "23:59:60", "9:30", "08:75", "8点30"):
            self.assertEqual(self.clean(base_row(visit_time=bad)).reject_code, "E04", bad)

    def test_fee_boundaries_and_precision(self) -> None:
        self.assertEqual(self.clean(base_row(fee="0.00")).record.fee_cents, 0)
        self.assertEqual(self.clean(base_row(fee="100000.00")).record.fee_cents, 10_000_000)
        self.assertEqual(self.clean(base_row(fee="100000.01")).reject_code, "E06")
        self.assertEqual(self.clean(base_row(fee="-0.01")).reject_code, "E06")
        self.assertEqual(self.clean(base_row(fee="0.005")).record.fee_cents, 1)
        self.assertEqual(self.clean(base_row(fee="12.345")).record.fee_cents, 1235)
        for bad in ("abc", "NaN", "Infinity", "-Infinity", "1e999"):
            self.assertEqual(self.clean(base_row(fee=bad)).reject_code, "E06", bad)
        self.assertEqual(self.clean(base_row(fee="   ")).reject_code, "E01")
        self.assertEqual(self.clean(base_row(fee="")).reject_code, "E01")

    def test_required_fields_and_enums(self) -> None:
        self.assertEqual(self.clean(base_row(patient_id="   ")).reject_code, "E01")
        self.assertEqual(self.clean(base_row(department="")).reject_code, "E01")
        self.assertEqual(self.clean(base_row(visit_type="住院")).reject_code, "E05")
        self.assertEqual(self.clean(base_row(status="已归档")).reject_code, "E05")
        self.assertEqual(self.clean(base_row(status=" 已完成 ")).record.status, "已完成")
        self.assertEqual(self.clean(["only", "three", "columns"]).reject_code, "E01")
        self.assertEqual(self.clean(base_row(visit_id=" v001 ")).record.visit_id, "V001")

    def test_age_groups_left_closed_boundaries(self) -> None:
        self.assertEqual(age_to_group(0), "少年儿童（0–14岁）")
        self.assertEqual(age_to_group(14), "少年儿童（0–14岁）")
        self.assertEqual(age_to_group(15), "青年（15–34岁）")
        self.assertEqual(age_to_group(34), "青年（15–34岁）")
        self.assertEqual(age_to_group(35), "中年（35–59岁）")
        self.assertEqual(age_to_group(59), "中年（35–59岁）")
        self.assertEqual(age_to_group(60), "老年（≥60岁）")
        self.assertEqual(age_to_group(120), "老年（≥60岁）")
        self.assertEqual(age_to_group(None), AGE_GROUP_UNKNOWN)
        self.assertEqual(self.clean(base_row(age="120")).record.age, 120)
        self.assertIsNone(self.clean(base_row(age="121")).record.age)
        self.assertIsNone(self.clean(base_row(age="-1")).record.age)
        self.assertIsNone(self.clean(base_row(age="abc")).record.age)

    def test_diagnosis_fallback_is_soft(self) -> None:
        outcome = self.clean(base_row(diagnosis_code=""))
        self.assertIsNotNone(outcome.record)
        self.assertTrue(outcome.diagnosis_fallback)
        self.assertEqual(outcome.record.diagnosis_code, "未分类")
        outcome = self.clean(base_row(diagnosis_code="I10<script>"))
        self.assertIsNotNone(outcome.record)
        self.assertEqual(outcome.record.diagnosis_code, "未分类")

    def test_duplicate_is_case_insensitive_after_trim(self) -> None:
        cleaner = VisitCleaner()
        first = cleaner.clean(base_row(visit_id="v900"), 2)
        second = cleaner.clean(base_row(visit_id=" V900 "), 3)
        self.assertIsNotNone(first.record)
        self.assertEqual(second.reject_code, "E07")


if __name__ == "__main__":
    unittest.main()

