"""Offline CLI tests (subprocess `python -m revguard ...`)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import DEMO, ROOT, demo, load


def run_cli(*args, timeout=120):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "revguard", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


class CliSmokeTests(unittest.TestCase):
    def test_version(self):
        proc = run_cli("version")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("revguard 0.1.0", proc.stdout)

    def test_help_lists_commands(self):
        proc = run_cli("--help")
        self.assertEqual(proc.returncode, 0)
        for cmd in ("doctor", "snapshot", "init-contract", "check", "diff", "mcp", "version"):
            self.assertIn(cmd, proc.stdout)


class CliCheckTests(unittest.TestCase):
    def test_check_pass_exit_zero(self):
        proc = run_cli("check",
                       "--baseline", str(demo("quick-baseline.json")),
                       "--candidate", str(demo("quick-fixed.snapshot.json")),
                       "--contract", str(demo("quickstart-import-accepted.json")),
                       "--quiet")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertIn("119/119", proc.stdout)

    def test_check_fail_exit_two(self):
        proc = run_cli("check",
                       "--baseline", str(demo("quick-baseline.json")),
                       "--candidate", str(demo("quick-bad-supplier.snapshot.json")),
                       "--contract", str(demo("quickstart-minimal.json")),
                       "--quiet")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("FAIL", proc.stdout)
        self.assertIn("116/117", proc.stdout)

    def test_check_writes_report_and_json(self):
        with tempfile.TemporaryDirectory() as td:
            report = Path(td) / "report.md"
            js = Path(td) / "result.json"
            proc = run_cli("check",
                           "--baseline", str(demo("quick-baseline.json")),
                           "--candidate", str(demo("quick-bad-rename.snapshot.json")),
                           "--contract", str(demo("quickstart-minimal.json")),
                           "--report", str(report), "--json-out", str(js), "--quiet")
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("FAIL", proc.stdout)
            text = report.read_text(encoding="utf-8")
            self.assertIn("保留网络 VCC_IN", text)
            self.assertIn("R99.1", text)
            self.assertIn("通过 112，未通过 5", text)
            self.assertEqual(load(js)["verdict"], "FAIL")

    def test_missing_input_exit_one(self):
        proc = run_cli("check", "--baseline", "nope.json", "--candidate", "nope.json")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("文件不存在", proc.stderr)

    def test_invalid_contract_exit_one_with_clear_message(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad-contract.json"
            bad.write_text(json.dumps({
                "schema": "revguard.contract/1",
                "gates": {"maxNewPcbViolations": "0"},
            }), encoding="utf-8")
            proc = run_cli("check",
                           "--baseline", str(demo("quick-baseline.json")),
                           "--candidate", str(demo("quick-baseline.json")),
                           "--contract", str(bad), "--quiet")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("输入错误", proc.stderr)
            self.assertIn("gates.maxNewPcbViolations", proc.stderr)


class CliInitContractTests(unittest.TestCase):
    def test_init_contract_writes_file(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "c.json"
            proc = run_cli("init-contract", "--snapshot", str(demo("quick-baseline.json")),
                           "--out", str(out), "--title", "测试合同",
                           "--allow-change-nets", "VCC,GND", "--max-new-pcb-violations", "0")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            contract = load(out)
            self.assertEqual(contract["title"], "测试合同")
            self.assertNotIn("VCC", contract["preserve"]["nets"])
            self.assertNotIn("GND", contract["preserve"]["nets"])
            self.assertEqual(contract["gates"]["maxNewPcbViolations"], 0)

    def test_selfcheck_generated_contract_passes(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "c.json"
            run_cli("init-contract", "--snapshot", str(demo("quick-baseline.json")), "--out", str(out))
            proc = run_cli("check", "--baseline", str(demo("quick-baseline.json")),
                           "--candidate", str(demo("quick-baseline.json")), "--contract", str(out), "--quiet")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("PASS", proc.stdout)


class CliDiffTests(unittest.TestCase):
    def test_diff(self):
        proc = run_cli("diff", "--baseline", str(demo("quick-baseline.json")),
                       "--candidate", str(demo("quick-fixed.snapshot.json")))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("PCB: failed/1 → failed/11", proc.stdout)


if __name__ == "__main__":
    unittest.main()
