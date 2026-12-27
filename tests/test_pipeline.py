from __future__ import annotations

import csv
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from medflow.constants import REJECT_ORDER, VISIT_STATUSES
from medflow.generator import generate_raw_visits, write_metadata
from medflow.pipeline import run_pipeline
from tests.support import local_tempdir


class PipelineIntegrationTests(unittest.TestCase):
    ROWS = 8000
    SEED = 2026

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = local_tempdir("pipe-")
        cls.tmp = Path(cls._tmp.name)
        cls.raw = cls.tmp / "data" / "visits_raw.csv"
        cls.meta = generate_raw_visits(rows=cls.ROWS, seed=cls.SEED, out_path=cls.raw)
        write_metadata(cls.meta, cls.raw.with_suffix(".meta.json"))
        cls.db = cls.tmp / "build" / "medflow.sqlite3"
        cls.artifacts = cls.tmp / "artifacts"
        cls.metrics = run_pipeline(cls.raw, cls.db, cls.artifacts, echo=False)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        return conn

    def test_metrics_quality_and_invariants(self) -> None:
        m = self.metrics
        q = m["data_quality"]
        self.assertEqual(q["raw_rows"], self.ROWS)
        self.assertEqual(q["raw_rows"], q["clean_rows"] + q["rejected_rows"])
        self.assertEqual(q["clean_rows"], q["completed_rows"] + q["excluded_non_completed_rows"])
        self.assertEqual(sum(r["count"] for r in q["rejections"]), q["rejected_rows"])
        self.assertEqual(q["departments_in_data"], 12)
        self.assertGreater(q["completed_rows"], 0)
        self.assertGreater(q["rejected_rows"], 0)
        self.assertTrue(all(q["invariants"].values()), q["invariants"])
        self.assertEqual([r["code"] for r in q["rejections"]], list(REJECT_ORDER))
        self.assertEqual(m["input"]["generator"], "medflow-synth-v1")
        self.assertEqual(m["input"]["seed"], self.SEED)
        self.assertEqual(m["input"]["sha256"], self.meta["sha256"])
        self.assertTrue(m["input"]["metadata_sha_matches"])
        self.assertEqual(m["generator_version"], "medflow-synth-v1")
        self.assertGreater(m["phases_seconds"]["total_to_commit"], 0)
        self.assertGreater(m["throughput"]["raw_rows_per_second_total"], 0)
        self.assertEqual(m["warehouse"]["bytes"], self.db.stat().st_size)
        self.assertTrue(self.db.is_file())
        self.assertFalse(self.db.with_name(self.db.name + ".building").exists())
        self.assertEqual(m["environment"]["sqlite"], sqlite3.sqlite_version)

    def test_run_ledger_and_quality_json_match_database(self) -> None:
        conn = self.connect()
        run = conn.execute("SELECT * FROM etl_run WHERE run_id = 1").fetchone()
        conn.close()
        q = self.metrics["data_quality"]
        self.assertEqual(run["pipeline_version"], self.metrics["pipeline_version"])
        self.assertEqual(run["input_sha256"], self.meta["sha256"])
        self.assertEqual(run["input_bytes"], self.meta["bytes"])
        self.assertEqual(run["raw_rows"], q["raw_rows"])
        self.assertEqual(run["clean_rows"], q["clean_rows"])
        self.assertEqual(run["rejected_rows"], q["rejected_rows"])
        self.assertEqual(run["completed_rows"], q["completed_rows"])
        self.assertEqual(run["excluded_non_completed_rows"], q["excluded_non_completed_rows"])
        self.assertEqual(run["dept_normalized_rows"], q["soft_quality"]["dept_normalized_rows"])
        self.assertEqual(run["age_imputed_rows"], q["soft_quality"]["age_imputed_rows"])
        self.assertEqual(run["gender_imputed_rows"], q["soft_quality"]["gender_imputed_rows"])
        self.assertEqual(run["insurance_imputed_rows"], q["soft_quality"]["insurance_imputed_rows"])
        self.assertIsInstance(run["seed"], int)
        evidence_dir = self.artifacts / "evidence"
        self.assertEqual(json.loads((evidence_dir / "run_metrics.json").read_text(encoding="utf-8"))["data_quality"], q)
        self.assertEqual(json.loads((evidence_dir / "data_quality.json").read_text(encoding="utf-8")), q)
        self.assertIn("raw_eq_clean_plus_rejected", q["invariants"])

    def test_quarantine_audit_rows(self) -> None:
        conn = self.connect()
        rows = conn.execute("SELECT * FROM quarantine_visit ORDER BY source_row").fetchall()
        counts = {
            r["reject_code"]: r["n"]
            for r in conn.execute("SELECT reject_code, COUNT(*) AS n FROM quarantine_visit GROUP BY reject_code")
        }
        conn.close()
        self.assertEqual(len(rows), self.metrics["data_quality"]["rejected_rows"])
        expected = {r["code"]: r["count"] for r in self.metrics["data_quality"]["rejections"] if r["count"] > 0}
        self.assertEqual(counts, expected)
        # 8000 行下每类注入都应至少出现一次（固定 seed 的可复核实验数据）。
        for code in REJECT_ORDER:
            self.assertGreater(counts.get(code, 0), 0, code)
        self.assertEqual(len({r["source_row"] for r in rows}), len(rows))
        for r in rows:
            self.assertGreaterEqual(r["source_row"], 2)
            self.assertTrue(r["reject_code"].startswith("E"))
            raw = json.loads(r["raw_record"])
            self.assertEqual(len(raw), 12)
            self.assertTrue(r["reject_detail"])
        e07 = [r for r in rows if r["reject_code"] == "E07"]
        self.assertTrue(all("首次有效记录位于第" in r["reject_detail"] for r in e07))

    def test_fact_table_and_mart_semantics(self) -> None:
        conn = self.connect()
        run = conn.execute("SELECT * FROM etl_run WHERE run_id = 1").fetchone()
        fact_total = conn.execute("SELECT COUNT(*) AS n FROM fact_visit").fetchone()["n"]
        completed = conn.execute("SELECT COUNT(*) AS n FROM fact_visit WHERE is_completed = 1").fetchone()["n"]
        self.assertEqual(fact_total, run["clean_rows"])
        self.assertEqual(completed, run["completed_rows"])
        # 非已完成状态只存在于事实表，不进入任何完成口径。
        non_completed = conn.execute("SELECT COUNT(*) AS n FROM fact_visit WHERE is_completed = 0").fetchone()["n"]
        self.assertEqual(non_completed, run["excluded_non_completed_rows"])
        self.assertGreater(non_completed, 0)
        status_counts = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) n FROM fact_visit GROUP BY status")}
        self.assertEqual(set(status_counts), set(VISIT_STATUSES))
        kpi = dict(conn.execute("SELECT * FROM mart_kpis").fetchone())
        self.assertEqual(kpi["total_visits"], completed)
        self.assertEqual(kpi["total_visits"], self.metrics["data_quality"]["completed_rows"])
        self.assertEqual(kpi["departments_with_visits"], 12)
        self.assertEqual(kpi["total_fee_cents"], conn.execute("SELECT SUM(fee_cents) FROM fact_visit WHERE is_completed=1").fetchone()[0])
        depts = [dict(r) for r in conn.execute("SELECT * FROM mart_department_visits ORDER BY dept_rank")]
        self.assertEqual(len(depts), 12)
        self.assertEqual([d["dept_rank"] for d in depts], list(range(1, 13)))
        self.assertEqual(sum(d["visits"] for d in depts), completed)
        self.assertEqual([d["visits"] for d in depts], sorted([d["visits"] for d in depts], reverse=True))
        # 同量时按科室名二进制升序，排名稳定。
        keys = [(-d["visits"], d["department"]) for d in depts]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(depts[0]["department"], kpi["busiest_department"])
        self.assertEqual(depts[0]["visits"], kpi["busiest_department_visits"])
        self.assertAlmostEqual(sum(d["share_pct"] for d in depts), 100.0, delta=0.05)
        for d in depts:
            actual = conn.execute(
                "SELECT COUNT(*) AS n FROM fact_visit WHERE is_completed=1 AND department=?", (d["department"],)
            ).fetchone()["n"]
            self.assertEqual(d["visits"], actual, d["department"])
            self.assertRegex(d["peak_month"], r"^2025-\d{2}$")
            peak = conn.execute(
                "SELECT COUNT(*) AS n FROM fact_visit WHERE is_completed=1 AND department=? AND substr(visit_date,1,7)=?",
                (d["department"], d["peak_month"]),
            ).fetchone()["n"]
            self.assertEqual(d["peak_month_visits"], peak)
        # 费用均来自已完成就诊，且不存在负费用。
        self.assertGreater(kpi["total_fee_cents"], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) n FROM fact_visit WHERE fee_cents < 0").fetchone()["n"], 0)
        conn.close()

    def test_secondary_marts_reconcile(self) -> None:
        conn = self.connect()
        completed = self.metrics["data_quality"]["completed_rows"]
        monthly = conn.execute("SELECT * FROM mart_monthly_visits ORDER BY month").fetchall()
        self.assertEqual(len(monthly), 12)
        self.assertEqual([m["month"] for m in monthly], [f"2025-{i:02d}" for i in range(1, 13)])
        self.assertEqual(sum(m["visits"] for m in monthly), completed)
        self.assertAlmostEqual(sum(m["share_pct"] for m in monthly), 100.0, delta=0.08)
        md = conn.execute("SELECT * FROM mart_monthly_department").fetchall()
        self.assertEqual(sum(r["visits"] for r in md), completed)
        self.assertEqual(sum(1 for r in md), 144)
        daily = conn.execute("SELECT * FROM mart_daily_visits").fetchall()
        self.assertEqual(sum(r["visits"] for r in daily), completed)
        self.assertEqual(len(daily), 365)
        self.assertTrue(all(r["visit_date"].startswith("2025-") for r in daily))
        hourly = conn.execute("SELECT * FROM mart_hourly_visits").fetchall()
        self.assertEqual(sum(r["visits"] for r in hourly), completed)
        self.assertTrue(all(0 <= r["hour"] <= 23 for r in hourly))
        ages = conn.execute("SELECT * FROM mart_age_groups ORDER BY sort_order").fetchall()
        self.assertEqual([r["sort_order"] for r in ages], [1, 2, 3, 4, 5])
        self.assertEqual(sum(r["visits"] for r in ages), completed)
        self.assertGreater(ages[4]["visits"], 0, "软质量规则应产出年龄未知组且仍计入就诊量")
        for table in ("mart_gender_visits", "mart_insurance_visits"):
            total = conn.execute(f"SELECT SUM(visits) s FROM {table}").fetchone()["s"]
            self.assertEqual(total, completed, table)
        conn.close()

    def test_csv_exports_are_utf8_bom_and_row_counts(self) -> None:
        tables = self.artifacts / "tables"
        expected = {
            "department_visits.csv": 12,
            "monthly_visits.csv": 12,
            "monthly_department.csv": 144,
            "daily_visits.csv": 365,
            "hourly_visits.csv": 24,
            "age_groups.csv": 5,
            "gender_visits.csv": 3,
            "insurance_visits.csv": 5,
            "quality_rejections.csv": 7,
        }
        self.assertEqual(set(p.name for p in tables.glob("*.csv")), set(expected))
        self.assertEqual(self.metrics["exported_csv_rows"], expected)
        for name, count in expected.items():
            path = tables / name
            self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"), name)
            with open(path, "r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(len(rows) - 1, count, name)
            self.assertTrue(all(len(r) == len(rows[0]) for r in rows), name)
        with open(tables / "department_visits.csv", "r", encoding="utf-8-sig", newline="") as handle:
            dept_rows = list(csv.DictReader(handle))
        self.assertEqual([int(r["rank"]) for r in dept_rows], list(range(1, 13)))
        self.assertEqual(sum(int(r["visits"]) for r in dept_rows), self.metrics["data_quality"]["completed_rows"])
        for r in dept_rows:
            self.assertRegex(r["total_fee_yuan"], r"^\d+\.\d{2}$")
            self.assertRegex(r["avg_fee_yuan"], r"^\d+\.\d{2}$")
        with open(tables / "quality_rejections.csv", "r", encoding="utf-8-sig", newline="") as handle:
            quality_rows = list(csv.DictReader(handle))
        self.assertEqual([r["reject_code"] for r in quality_rows], list(REJECT_ORDER))
        self.assertEqual(sum(int(r["rejected_rows"]) for r in quality_rows), self.metrics["data_quality"]["rejected_rows"])
        with open(tables / "hourly_visits.csv", "r", encoding="utf-8-sig", newline="") as handle:
            hourly = list(csv.DictReader(handle))
        self.assertEqual([int(r["hour"]) for r in hourly], list(range(24)))
        self.assertEqual(sum(int(r["visits"]) for r in hourly), self.metrics["data_quality"]["completed_rows"])

    def test_rebuild_is_idempotent_and_atomic(self) -> None:
        tables = self.artifacts / "tables"
        before = {p.name: p.read_bytes() for p in tables.glob("*.csv")}
        first_quality = self.metrics["data_quality"]
        second = run_pipeline(self.raw, self.db, self.artifacts, echo=False)
        after = {p.name: p.read_bytes() for p in tables.glob("*.csv")}
        self.assertEqual(before, after)
        self.assertEqual(first_quality, second["data_quality"])
        self.assertFalse(self.db.with_name(self.db.name + ".building").exists())
        conn = self.connect()
        self.assertEqual(conn.execute("SELECT COUNT(*) n FROM etl_run").fetchone()["n"], 1)
        conn.close()


if __name__ == "__main__":
    unittest.main()
