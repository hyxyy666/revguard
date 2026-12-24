"""Offline tests for report rendering and diff text."""

from __future__ import annotations

import unittest

from tests.helpers import demo, load

from revguard.contract import load_contract
from revguard.gate import diff_snapshots, evaluate
from revguard.report import render_diff_text, render_report


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = load(demo("quick-baseline.json"))
        cls.fixed = load(demo("quick-fixed.snapshot.json"))
        cls.supplier = load(demo("quick-bad-supplier.snapshot.json"))
        cls.minimal = load_contract(demo("quickstart-minimal.json"))
        cls.accepted = load_contract(demo("quickstart-import-accepted.json"))

    def test_pass_report(self):
        text = render_report(evaluate(self.accepted, self.base, self.fixed), self.accepted)
        self.assertIn("# RevGuard 改板验证报告", text)
        self.assertIn("PASS", text)
        self.assertIn("quickstart-import-accepted", text)
        self.assertIn("检查项：119 项，通过 119，未通过 0", text)
        self.assertIn("未通过项", text)
        self.assertIn("不替代人工电气评审与实测", text)

    def test_fail_report_lists_failed_checks(self):
        text = render_report(evaluate(self.minimal, self.base, self.supplier), self.minimal)
        self.assertIn("FAIL", text)
        self.assertIn("保留料号 R1", text)
        self.assertIn("器件 R1 料号被改", text)
        self.assertIn("C176465", text)
        self.assertIn("C9999999", text)

    def test_report_without_contract(self):
        text = render_report(evaluate(self.minimal, self.base, self.fixed))
        self.assertIn("RevGuard", text)

    def test_render_diff_text(self):
        d = diff_snapshots(self.base, self.fixed)
        text = render_diff_text(d)
        self.assertIn("原理图网表差异", text)
        self.assertIn("PCB: failed/1 → failed/11 (新增 9，修复 1)", text)
        self.assertIn("不一致 → 一致", text)

    def test_render_diff_text_no_changes(self):
        d = diff_snapshots(self.base, self.base)
        text = render_diff_text(d)
        self.assertIn("（无）", text)


if __name__ == "__main__":
    unittest.main()
