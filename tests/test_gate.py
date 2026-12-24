"""Offline tests for the gate (contract evaluation) and snapshot diff."""

from __future__ import annotations

import copy
import unittest

from tests.helpers import demo, load, mini_contract, mini_snapshot

from revguard.contract import load_contract
from revguard.gate import diff_snapshots, evaluate


def failed_ids(result):
    return [c["id"] for c in result["checks"] if c["status"] != "PASS"]


class DemoWorkflowTests(unittest.TestCase):
    """End-to-end offline workflow on the real quickstart project snapshots."""

    @classmethod
    def setUpClass(cls):
        cls.base = load(demo("quick-baseline.json"))
        cls.fixed = load(demo("quick-fixed.snapshot.json"))
        cls.supplier = load(demo("quick-bad-supplier.snapshot.json"))
        cls.rename = load(demo("quick-bad-rename.snapshot.json"))
        cls.minimal = load_contract(demo("quickstart-minimal.json"))
        cls.strict = load_contract(demo("quickstart-import-strict.json"))
        cls.accepted = load_contract(demo("quickstart-import-accepted.json"))

    def test_selfcheck_baseline_vs_baseline_passes(self):
        r = evaluate(self.minimal, self.base, self.base)
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["summary"], {"total": 117, "passed": 117, "failed": 0})
        self.assertEqual(r["schema"], "revguard.gate/1")

    def test_fixed_under_minimal_fails_new_pcb_violations(self):
        r = evaluate(self.minimal, self.base, self.fixed)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(failed_ids(r), ["gate.maxNewPcbViolations"])
        self.assertEqual(r["summary"]["passed"], 116)
        self.assertEqual(r["summary"]["total"], 117)

    def test_fixed_under_strict_fails_both_gates(self):
        r = evaluate(self.strict, self.base, self.fixed)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(r["summary"], {"total": 119, "passed": 117, "failed": 2})
        self.assertEqual(failed_ids(r), ["gate.maxNewPcbViolations", "gate.maxPcbDrcViolations"])

    def test_fixed_under_accepted_passes(self):
        r = evaluate(self.accepted, self.base, self.fixed)
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["summary"], {"total": 119, "passed": 119, "failed": 0})
        self.assertEqual(r["diff"]["consistency"]["before"], False)
        self.assertEqual(r["diff"]["consistency"]["after"], True)

    def test_bad_supplier_caught_by_bom_check(self):
        r = evaluate(self.minimal, self.base, self.supplier)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(failed_ids(r), ["preserve.bomPart.R1"])
        self.assertEqual(r["summary"], {"total": 117, "passed": 116, "failed": 1})

    def test_bad_rename_caught_by_netlist_and_part_checks(self):
        r = evaluate(self.minimal, self.base, self.rename)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(
            failed_ids(r),
            [
                "preserve.net.$1N6954",
                "preserve.net.VCC_IN",
                "preserve.component.R1",
                "preserve.footprint.R1",
                "preserve.bomPart.R1",
            ],
        )
        self.assertEqual(r["summary"], {"total": 117, "passed": 112, "failed": 5})


class GateRuleTests(unittest.TestCase):
    def test_net_add_and_remove_permissions(self):
        base = mini_snapshot()
        cand = mini_snapshot(nets={"VCC": ["R1.1", "R2.1", "R3.1"], "GND": ["R1.2"]})

        c = mini_contract(preserve={"nets": {"VCC": {"pins": ["R1.1", "R2.1"], "allowAdd": False, "allowRemove": False},
                                              "GND": {"pins": ["R1.2", "R2.2"], "allowAdd": False, "allowRemove": False}},
                                    "components": [], "footprints": {}, "bomParts": {}})
        r = evaluate(c, base, cand)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(failed_ids(r), ["preserve.net.VCC", "preserve.net.GND"])

        c["preserve"]["nets"]["VCC"]["allowAdd"] = True
        c["preserve"]["nets"]["GND"]["allowRemove"] = True
        r = evaluate(c, base, cand)
        self.assertEqual(r["verdict"], "PASS")

    def test_missing_net_is_reported(self):
        base = mini_snapshot()
        cand = mini_snapshot(nets={"VCC": ["R1.1", "R2.1"]})
        c = mini_contract(preserve={"nets": {"GND": {"pins": ["R1.2", "R2.2"], "allowAdd": False, "allowRemove": False}},
                                    "components": [], "footprints": {}, "bomParts": {}})
        r = evaluate(c, base, cand)
        self.assertEqual(failed_ids(r), ["preserve.net.GND"])
        msg = r["checks"][0]["message"]
        self.assertIn("网络消失", msg)

    def test_footprint_and_bom_strictness(self):
        base = mini_snapshot()
        cand = mini_snapshot()
        cand = copy.deepcopy(cand)
        cand["schematic"]["components"]["R1"]["footprintName"] = "R0805"
        cand["schematic"]["components"]["R1"]["supplierPart"] = "C2"
        c = mini_contract(preserve={"nets": {}, "components": ["R1"],
                                    "footprints": {"R1": "R0603"}, "bomParts": {"R1": "C1"}})
        r = evaluate(c, base, cand)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(failed_ids(r), ["preserve.footprint.R1", "preserve.bomPart.R1"])
        msgs = " ".join(chk["message"] for chk in r["checks"] if chk["status"] == "FAIL")
        self.assertIn("R0805", msgs)
        self.assertIn("C2", msgs)

    def test_intent_checks(self):
        base = mini_snapshot()
        cand = mini_snapshot(nets={"VCC": ["R1.1", "R2.1"], "GND": ["R1.2", "R2.2"]})
        c = mini_contract(intent={
            "nets": {"VCC": {"requirePins": ["R1.1"], "forbidPins": ["R1.2"]},
                     "GND": {"requirePins": ["R1.2"], "forbidPins": ["R1.1"]}},
            "componentsPresent": ["R1"],
            "componentsAbsent": ["R2"],
        })
        r = evaluate(c, base, cand)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("intent.absent.R2", failed_ids(r))
        self.assertEqual(
            [i for i in failed_ids(r) if i.startswith("intent.net")],
            [],
        )
        # R1.1 is NOT in GND -> forbidPins check on GND for R1.1 passes
        intent_passed = [x for x in r["checks"] if x["status"] == "PASS" and x["kind"] == "intent.net"]
        self.assertEqual(len(intent_passed), 4)

    def test_pcb_match_gate(self):
        base = mini_snapshot(match=True)
        cand = mini_snapshot(match=False)
        cand["consistency"]["differences"] = [{"pin": "R1.1", "schematicNet": "VCC", "pcbNet": "GND"}]
        c = mini_contract(gates={"pcbSchematicNetlistMatch": True})
        r = evaluate(c, base, cand)
        self.assertEqual(failed_ids(r), ["gate.pcbSchematicNetlistMatch"])
        check = next(x for x in r["checks"] if x["id"] == "gate.pcbSchematicNetlistMatch")
        self.assertIn("1 处", check["message"])

    def test_schematic_error_and_warning_caps(self):
        base = mini_snapshot()
        cand = mini_snapshot(sch_drc={"broken": False, "total": 2, "errors": 1, "warnings": 1, "violations": [
            {"type": "Error", "rule": "R1", "objects": ["U1", "P1"]},
            {"type": "Warn", "rule": "W1", "objects": ["R1"]},
        ]})
        c = mini_contract(gates={"maxNewSchematicErrors": 1, "maxNewSchematicWarnings": 1})
        r = evaluate(c, base, cand)
        self.assertEqual(r["verdict"], "PASS")  # 1 new error + 1 new warning allowed
        c["gates"]["maxNewSchematicWarnings"] = 0
        r = evaluate(c, base, cand)
        self.assertEqual(failed_ids(r), ["gate.maxNewSchematicWarnings"])
        c["gates"]["maxNewSchematicErrors"] = 0
        r = evaluate(c, base, cand)
        self.assertEqual(failed_ids(r), ["gate.maxNewSchematicErrors", "gate.maxNewSchematicWarnings"])

    def test_allowed_pcb_rules_are_ignored(self):
        base = mini_snapshot()
        cand = mini_snapshot(pcb_drc={"broken": False, "state": "failed", "totalCount": 1, "failedItems": 1, "violations": [
            {"ruleName": "safeClearance", "errorType": "Safe Spacing", "explanation": "x", "obj1": "a", "obj2": "b"},
        ]})
        c = mini_contract(gates={"maxNewPcbViolations": 0, "allowedPcbRules": ["safeClearance"]})
        self.assertEqual(evaluate(c, base, cand)["verdict"], "PASS")
        c["gates"]["allowedPcbRules"] = []
        self.assertEqual(evaluate(c, base, cand)["verdict"], "FAIL")

    def test_duplicate_pcb_violations_are_deduplicated(self):
        base = mini_snapshot()
        viol = {"ruleName": "Common", "errorType": "No Connection", "explanation": "open", "obj1": "e1", "obj2": ""}
        cand = mini_snapshot(pcb_drc={"broken": False, "state": "failed", "totalCount": 2, "failedItems": 2,
                                      "violations": [viol, dict(viol)]})
        c = mini_contract(gates={"maxNewPcbViolations": 1})
        self.assertEqual(evaluate(c, base, cand)["verdict"], "PASS")


class DiffTests(unittest.TestCase):
    def test_diff_baseline_vs_fixed(self):
        base = load(demo("quick-baseline.json"))
        fixed = load(demo("quick-fixed.snapshot.json"))
        d = diff_snapshots(base, fixed)
        self.assertEqual(d["nets"], {"added": [], "removed": [], "changed": []})
        self.assertEqual(d["components"]["changed"], [])
        self.assertEqual(d["pcbDrc"]["before"]["totalCount"], 1)
        self.assertEqual(d["pcbDrc"]["after"]["totalCount"], 11)
        self.assertEqual(len(d["pcbDrc"]["newViolations"]), 9)
        self.assertEqual(len(d["pcbDrc"]["fixedViolations"]), 1)
        self.assertFalse(d["consistency"]["before"])
        self.assertTrue(d["consistency"]["after"])

    def test_diff_bad_supplier(self):
        base = load(demo("quick-baseline.json"))
        bad = load(demo("quick-bad-supplier.snapshot.json"))
        d = diff_snapshots(base, bad)
        changed = {c["designator"]: c["changes"] for c in d["components"]["changed"]}
        self.assertEqual(changed["R1"]["supplierPart"], {"from": "C176465", "to": "C9999999"})

    def test_diff_bad_rename(self):
        base = load(demo("quick-baseline.json"))
        bad = load(demo("quick-bad-rename.snapshot.json"))
        d = diff_snapshots(base, bad)
        self.assertIn("R1", [c["designator"] for c in d["components"]["removed"]])
        self.assertIn("R99", [c["designator"] for c in d["components"]["added"]])
        self.assertIn("VCC_IN", [n["name"] for n in d["nets"]["changed"]])

    def test_diff_identical_is_empty(self):
        base = load(demo("quick-baseline.json"))
        d = diff_snapshots(base, base)
        self.assertEqual(d["nets"], {"added": [], "removed": [], "changed": []})
        self.assertEqual(d["components"], {"added": [], "removed": [], "changed": []})
        self.assertEqual(d["pcbDrc"]["newViolations"], [])


if __name__ == "__main__":
    unittest.main()
