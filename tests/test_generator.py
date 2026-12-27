from __future__ import annotations

import csv
import hashlib
import tempfile
import unittest
from datetime import date
from pathlib import Path

from medflow.constants import OBS_END, OBS_START, RAW_HEADER
from medflow.generator import generate_raw_visits
from tests.support import local_tempdir


class GeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = local_tempdir("gen-")
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_same_seed_is_byte_identical_and_different_seed_differs(self) -> None:
        m1 = generate_raw_visits(rows=3000, seed=77, out_path=self.tmp / "a.csv")
        m2 = generate_raw_visits(rows=3000, seed=77, out_path=self.tmp / "b.csv")
        m3 = generate_raw_visits(rows=3000, seed=78, out_path=self.tmp / "c.csv")
        self.assertEqual(m1["sha256"], m2["sha256"])
        self.assertEqual((self.tmp / "a.csv").read_bytes(), (self.tmp / "b.csv").read_bytes())
        self.assertNotEqual(m1["sha256"], m3["sha256"])
        self.assertEqual(m1["sha256"], hashlib.sha256((self.tmp / "a.csv").read_bytes()).hexdigest())
        self.assertEqual(m1["bytes"], (self.tmp / "a.csv").stat().st_size)
        self.assertEqual(m1["rows"], 3000)
        self.assertEqual(m1["seed"], 77)
        self.assertEqual(m1["generator"], "medflow-synth-v1")
        self.assertTrue(m1["synthetic_only"])

    def test_schema_row_count_and_observation_window(self) -> None:
        path = self.tmp / "visits.csv"
        meta = generate_raw_visits(rows=1500, seed=42, out_path=path)
        with open(path, "r", encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], list(RAW_HEADER))
        self.assertEqual(len(rows) - 1, 1500)
        self.assertEqual(len(meta["raw_columns"]), 12)
        self.assertEqual(meta["observation_window"], ["2025-01-01", "2025-12-31"])
        # 合法 ISO 日历日期中，绝大多数落在观察窗内；窗外的 2024-12-31 / 2026-01-01 是刻意注入的越界脏值。
        valid_dates = []
        for row in rows[1:]:
            try:
                parsed = date.fromisoformat(row[3])
            except ValueError:
                continue
            valid_dates.append(parsed)
        in_window = [d for d in valid_dates if OBS_START <= d <= OBS_END]
        out_of_window = {d for d in valid_dates if not (OBS_START <= d <= OBS_END)}
        self.assertGreater(len(in_window), 1400)
        self.assertLessEqual(out_of_window, {date(2024, 12, 31), date(2026, 1, 1)})
        # visit_id / patient_id 均为合成编号，不包含姓名或证件号。
        sample = rows[1]
        self.assertRegex(sample[0], r"^V\d{9}$")
        self.assertRegex(sample[1], r"^P[0-9A-F]{8}$")

    def test_anomalies_are_actually_injected(self) -> None:
        meta = generate_raw_visits(rows=8000, seed=42, out_path=self.tmp / "dirty.csv")
        injected = meta["injected_anomalies"]
        for key in ("inj_duplicate", "inj_dept_whitespace", "inj_dept_alias", "inj_missing_required",
                    "inj_invalid_date", "inj_invalid_time", "inj_invalid_status", "inj_negative_fee",
                    "inj_missing_age", "inj_missing_gender", "inj_missing_insurance"):
            self.assertGreater(injected.get(key, 0), 0, key)
        self.assertEqual(meta["rows"], 8000)
        self.assertEqual(sum(injected.values()), sum(meta["injected_anomalies"].values()))
        # 每行最多进入一个注入分支；可能未注入的干净行占多数。
        self.assertLess(sum(injected.values()), 8000)

    def test_invalid_rows_arg_and_overwrite_guard(self) -> None:
        with self.assertRaises(ValueError):
            generate_raw_visits(rows=0, seed=1, out_path=self.tmp / "zero.csv")
        out = self.tmp / "existing.csv"
        generate_raw_visits(rows=20, seed=1, out_path=out)
        with self.assertRaises(FileExistsError):
            generate_raw_visits(rows=20, seed=1, out_path=out, overwrite=False)


if __name__ == "__main__":
    unittest.main()
