from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from medflow.generator import generate_raw_visits
from medflow.pipeline import run_pipeline
from tests.reference_oracle import aggregate_reference
from tests.support import local_tempdir

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures" / "golden_raw.csv"


class IndependentOracleTests(unittest.TestCase):
    def test_oracle_matches_hand_expected_on_golden_fixture(self) -> None:
        ref = aggregate_reference(str(GOLDEN))
        self.assertEqual(ref["raw_rows"], 37)
        self.assertEqual(ref["clean_rows"], 24)
        self.assertEqual(ref["rejected_rows"], 13)
        self.assertEqual(ref["completed_rows"], 20)
        self.assertEqual(ref["excluded_rows"], 4)
        self.assertEqual(ref["reject_counts"], {"E01": 3, "E02": 1, "E03": 2, "E04": 1, "E05": 2, "E06": 2, "E07": 2})
        expected = {}
        with open(ROOT / "tests" / "fixtures" / "expected_department_visits.csv", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                expected[row["department"]] = int(row["visits"])
        self.assertEqual(ref["dept_visits"], expected)
        self.assertEqual(ref["status_counts"], {"已完成": 20, "已取消": 2, "退号": 1, "未到诊": 1})

    def test_production_pipeline_matches_independent_oracle_on_synthetic_sample(self) -> None:
        with local_tempdir("oracle-") as tmp:
            root = Path(tmp)
            raw = root / "raw.csv"
            generate_raw_visits(rows=12000, seed=909, out_path=raw)
            artifacts = root / "artifacts"
            metrics = run_pipeline(raw, root / "db.sqlite3", artifacts, echo=False)
            ref = aggregate_reference(str(raw))
            q = metrics["data_quality"]
            self.assertEqual(q["raw_rows"], ref["raw_rows"])
            self.assertEqual(q["clean_rows"], ref["clean_rows"])
            self.assertEqual(q["rejected_rows"], ref["rejected_rows"])
            self.assertEqual(q["completed_rows"], ref["completed_rows"])
            self.assertEqual(q["excluded_non_completed_rows"], ref["excluded_rows"])
            self.assertEqual(q["clean_status_counts"], ref["status_counts"])
            production_counts = {r["code"]: r["count"] for r in q["rejections"] if r["count"]}
            self.assertEqual(production_counts, ref["reject_counts"])
            production_dept = {}
            with open(artifacts / "tables" / "department_visits.csv", "r", encoding="utf-8-sig", newline="") as handle:
                for row in csv.DictReader(handle):
                    production_dept[row["department"]] = int(row["visits"])
            self.assertEqual(production_dept, ref["dept_visits"])
            self.assertEqual(sum(production_dept.values()), ref["completed_rows"])


if __name__ == "__main__":
    unittest.main()
