from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from medflow.dashboard import build_dashboard, load_dashboard_data, render_html
from medflow.generator import generate_raw_visits
from medflow.pipeline import run_pipeline
from tests.support import local_tempdir


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = local_tempdir("dash-")
        cls.tmp = Path(cls._tmp.name)
        raw = cls.tmp / "raw.csv"
        generate_raw_visits(rows=6000, seed=314, out_path=raw)
        cls.db = cls.tmp / "medflow.sqlite3"
        cls.artifacts = cls.tmp / "artifacts"
        cls.metrics = run_pipeline(raw, cls.db, cls.artifacts, echo=False)
        cls.html_path = cls.artifacts / "dashboard" / "index.html"
        cls.result = build_dashboard(cls.db, cls.html_path, echo=False)
        cls.html = cls.html_path.read_text(encoding="utf-8")
        cls.data = load_dashboard_data(cls.db)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_output_is_self_contained_and_offline(self) -> None:
        self.assertTrue(self.html_path.is_file())
        self.assertGreater(self.result["bytes"], 50_000)
        self.assertEqual(self.result["bytes"], self.html_path.stat().st_size)
        self.assertTrue(self.html.startswith("<!DOCTYPE html>"))
        for forbidden in ("http://", "https://", "<script", "<link ", "@import", "src=\"//", "url(http"):
            self.assertNotIn(forbidden, self.html, forbidden)
        self.assertIn("<!DOCTYPE html>", self.html)
        self.assertIn("lang=\"zh-CN\"", self.html)
        self.assertIn("viewport", self.html)
        self.assertGreaterEqual(self.html.count("<svg"), 20)
        self.assertNotIn("NaN", self.html)
        self.assertNotIn(">None<", self.html)
        self.assertNotIn("nan%", self.html)
        self.assertEqual(self.result["completed_visits"], self.metrics["data_quality"]["completed_rows"])

    def test_core_acceptance_department_visits_rendered(self) -> None:
        for heading in ("医疗大数据临床分析看板", "科室就诊量排行", "月度就诊趋势", "科室 × 月份 就诊量热力图",
                        "全天就诊节律", "就诊人群结构", "数据治理账本", "科室运营明细"):
            self.assertIn(heading, self.html, heading)
        top = self.data["departments"][0]
        self.assertIn(f"{top['visits']:,}", self.html)
        self.assertIn(top["department"], self.html)
        for d in self.data["departments"]:
            self.assertGreater(d["visits"], 0)
            self.assertIn(d["department"], self.html)
            self.assertIn(f"{d['visits']:,}", self.html)
            self.assertIn(f"{d['share_pct']:.2f}%", self.html)
        self.assertIn(f"{self.data['kpis']['total_visits']:,}", self.html)
        self.assertIn("已完成口径", self.html)
        self.assertIn("合成数据 · 教学实训", self.html)
        self.assertIn("不含任何真实患者信息", self.html)

    def test_quality_panel_reports_real_counts(self) -> None:
        q = self.metrics["data_quality"]
        self.assertIn(f"{q['raw_rows']:,}", self.html)
        self.assertIn(f"{q['clean_rows']:,}", self.html)
        self.assertIn(f"{q['completed_rows']:,}", self.html)
        self.assertIn(f"{q['rejected_rows']:,}", self.html)
        self.assertIn(f"{q['excluded_non_completed_rows']:,}", self.html)
        for r in q["rejections"]:
            self.assertIn(r["code"], self.html)
        for code in ("E01", "E02", "E03", "E04", "E05", "E06", "E07"):
            self.assertIn(code, self.html)
        self.assertEqual(self.html.count('<span class="check-mark">'), 4)
        self.assertIn("quarantine_visit", self.html)
        self.assertIn("MedFlow Synth v1", self.html)

    def test_loader_invariants_and_deterministic_render(self) -> None:
        self.assertTrue(all(self.data["quality"]["invariants"].values()))
        self.assertEqual(len(self.data["departments"]), 12)
        self.assertEqual(len(self.data["monthly"]), 12)
        self.assertEqual(len(self.data["monthly_department"]), 144)
        self.assertEqual(len(self.data["hourly"]), 24)
        self.assertEqual(len(self.data["age_groups"]), 5)
        self.assertEqual(self.data["hourly"][2]["hour"], 2)
        self.assertEqual(render_html(load_dashboard_data(self.db)), self.html)
        # 展示层只读，不改动数仓内容。
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM fact_visit").fetchone()[0], self.metrics["data_quality"]["clean_rows"])
        conn.close()

    def test_missing_database_has_actionable_error(self) -> None:
        with self.assertRaises(FileNotFoundError) as ctx:
            build_dashboard(self.tmp / "no-such.sqlite3", self.tmp / "x.html", echo=False)
        self.assertIn("找不到数仓文件", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
