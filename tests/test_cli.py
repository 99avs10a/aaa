from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import ROOT, local_tempdir


def run_cli(*args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "medflow", *args],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )


class CliTests(unittest.TestCase):
    def test_help_and_version(self) -> None:
        r = run_cli("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        for word in ("generate", "etl", "dashboard", "all"):
            self.assertIn(word, r.stdout)
        r = run_cli("--version")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("MedFlow Insight 1.0.0", r.stdout)

    def test_all_command_end_to_end_and_evidence(self) -> None:
        with local_tempdir("cli-") as tmp:
            root = Path(tmp)
            raw = root / "data" / "raw.csv"
            db = root / "build" / "warehouse.sqlite3"
            artifacts = root / "artifacts"
            r = run_cli("all", "--rows", "1600", "--seed", "55", "--out-raw", str(raw), "--db", str(db), "--artifacts", str(artifacts))
            self.assertEqual(r.returncode, 0, r.stderr)
            for marker in ("[生成]", "[ETL]", "[看板]", "[完成]"):
                self.assertIn(marker, r.stdout)
            self.assertIn("SHA-256", r.stdout)
            self.assertTrue(raw.is_file())
            self.assertTrue(raw.with_suffix(".meta.json").is_file())
            self.assertTrue(db.is_file())
            self.assertTrue((artifacts / "dashboard" / "index.html").is_file())
            evidence = json.loads((artifacts / "evidence" / "run_metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(evidence["generation"]["rows"], 1600)
            self.assertEqual(evidence["generation"]["seed"], 55)
            self.assertGreater(evidence["generation"]["elapsed_seconds"], 0)
            self.assertGreater(evidence["all_seconds"], 0)
            self.assertGreater(evidence["pipeline_seconds"], 0)
            self.assertEqual(evidence["dashboard"]["completed_visits"], evidence["data_quality"]["completed_rows"])
            self.assertEqual(evidence["data_quality"]["raw_rows"], 1600)
            self.assertTrue(all(evidence["data_quality"]["invariants"].values()))
            # 同样输入重跑得到同样 SHA-256。
            r2 = run_cli("generate", "--rows", "1600", "--seed", "55", "--out", str(root / "again.csv"))
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertIn(evidence["generation"]["sha256"], r2.stdout)

    def test_error_is_nonzero_and_actionable(self) -> None:
        with local_tempdir("cli-err-") as tmp:
            r = run_cli("etl", "--input", str(Path(tmp) / "missing.csv"), "--db", str(Path(tmp) / "x.sqlite3"), "--artifacts", str(Path(tmp) / "a"))
            self.assertEqual(r.returncode, 1)
            self.assertIn("[错误]", r.stderr)
            self.assertIn("找不到输入文件", r.stderr)
            r = run_cli("dashboard", "--db", str(Path(tmp) / "missing.sqlite3"), "--out", str(Path(tmp) / "x.html"))
            self.assertEqual(r.returncode, 1)
            self.assertIn("找不到数仓文件", r.stderr)


if __name__ == "__main__":
    unittest.main()
