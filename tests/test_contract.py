"""Offline tests for change contracts."""

from __future__ import annotations

import unittest

from tests.helpers import demo, load, mini_snapshot

from revguard.contract import CONTRACT_SCHEMA, DEFAULT_GATES, load_contract, make_contract, validate_contract


class MakeContractTests(unittest.TestCase):
    def test_default_policy_keeps_everything(self):
        snap = mini_snapshot()
        c = make_contract(snap)
        self.assertEqual(c["schema"], CONTRACT_SCHEMA)
        self.assertEqual(sorted(c["preserve"]["nets"]), ["GND", "VCC"])
        self.assertEqual(c["preserve"]["nets"]["VCC"]["pins"], ["R1.1", "R2.1"])
        self.assertFalse(c["preserve"]["nets"]["VCC"]["allowAdd"])
        self.assertFalse(c["preserve"]["nets"]["VCC"]["allowRemove"])
        self.assertEqual(c["preserve"]["components"], ["R1", "R2"])
        self.assertEqual(c["preserve"]["footprints"], {"R1": "R0603", "R2": "R0603"})
        self.assertEqual(c["preserve"]["bomParts"], {"R1": "C1", "R2": "C1"})
        # mini_snapshot says consistency.match=True -> gate follows it
        self.assertTrue(c["gates"]["pcbSchematicNetlistMatch"])
        self.assertEqual(c["gates"]["maxNewPcbViolations"], 0)
        self.assertEqual(c["gates"]["maxNewSchematicErrors"], 0)
        self.assertIsNone(c["gates"]["maxPcbDrcViolations"])

    def test_pcb_match_follows_baseline_consistency(self):
        snap = mini_snapshot(match=False)
        c = make_contract(snap)
        self.assertFalse(c["gates"]["pcbSchematicNetlistMatch"])

    def test_allow_lists_and_explicit_toggle(self):
        c = make_contract(mini_snapshot(), allow_change_nets=["VCC"], allow_change_refs=["R2"],
                          enable_pcb_match=False, gates={"maxPcbDrcViolations": 3})
        self.assertNotIn("VCC", c["preserve"]["nets"])
        self.assertIn("GND", c["preserve"]["nets"])
        self.assertEqual(c["preserve"]["components"], ["R1"])
        self.assertNotIn("R2", c["preserve"]["footprints"])
        self.assertNotIn("R2", c["preserve"]["bomParts"])
        self.assertFalse(c["gates"]["pcbSchematicNetlistMatch"])
        self.assertEqual(c["gates"]["maxPcbDrcViolations"], 3)
        self.assertEqual(c["gates"]["maxNewPcbViolations"], 0)

    def test_custom_title_id_description(self):
        c = make_contract(mini_snapshot(), title="T", contract_id="cid", description="D")
        self.assertEqual((c["id"], c["title"], c["description"]), ("cid", "T", "D"))

    def test_make_contract_from_demo_baseline(self):
        base = load(demo("quick-baseline.json"))
        c = make_contract(base)
        self.assertEqual(len(c["preserve"]["nets"]), 16)
        self.assertEqual(len(c["preserve"]["components"]), 33)
        self.assertFalse(c["gates"]["pcbSchematicNetlistMatch"])


class ValidateContractTests(unittest.TestCase):
    def test_rejects_bad_schema_and_non_dict(self):
        with self.assertRaises(ValueError):
            validate_contract({"schema": "nope"})
        with self.assertRaises(ValueError):
            validate_contract([])

    def test_fills_defaults_and_normalizes_list_nets(self):
        out = validate_contract({
            "schema": CONTRACT_SCHEMA,
            "preserve": {"nets": {"VCC": ["R1.1", "R2.1"]}},
        })
        self.assertEqual(out["id"], "contract")
        self.assertEqual(out["intent"], {"nets": {}, "componentsPresent": [], "componentsAbsent": []})
        spec = out["preserve"]["nets"]["VCC"]
        self.assertEqual(spec["pins"], ["R1.1", "R2.1"])
        self.assertFalse(spec["allowAdd"])
        self.assertFalse(spec["allowRemove"])
        self.assertEqual(out["gates"]["maxNewPcbViolations"], 0)
        self.assertIn("bomParts", out["preserve"])
        self.assertIn("footprints", out["preserve"])

    def test_rejects_bad_net_spec(self):
        with self.assertRaises(ValueError):
            validate_contract({"schema": CONTRACT_SCHEMA, "preserve": {"nets": {"VCC": 5}}})

    def test_rejects_non_string_top_level_fields(self):
        for field, bad in (("id", 1), ("title", []), ("description", {}),
                           ("version", 0), ("version", "1"), ("version", True),
                           ("baseline", []), ("baseline", {"capturedAt": 5}),
                           ("baseline", {"project": 5})):
            with self.subTest(field=field, bad=bad):
                with self.assertRaises(ValueError):
                    validate_contract({"schema": CONTRACT_SCHEMA, field: bad})

    def test_rejects_bad_preserve_types(self):
        cases = [
            {"preserve": []},
            {"preserve": {"nets": []}},
            {"preserve": {"nets": {"VCC": ["R1.1", 5]}}},
            {"preserve": {"nets": {"VCC": {"pins": "R1.1"}}}},
            {"preserve": {"nets": {"VCC": {"allowAdd": "yes"}}}},
            {"preserve": {"nets": {"VCC": {"allowRemove": 1}}}},
            {"preserve": {"components": "R1"}},
            {"preserve": {"components": ["R1", 2]}},
            {"preserve": {"footprints": {"R1": 5}}},
            {"preserve": {"bomParts": []}},
        ]
        for body in cases:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    validate_contract({"schema": CONTRACT_SCHEMA, **body})

    def test_rejects_bad_intent_types(self):
        cases = [
            {"intent": []},
            {"intent": {"nets": []}},
            {"intent": {"nets": {"VCC": ["R1.1"]}}},
            {"intent": {"nets": {"VCC": {"requirePins": "R1.1"}}}},
            {"intent": {"nets": {"VCC": {"forbidPins": ["R1.1", 3]}}}},
            {"intent": {"componentsPresent": "R1"}},
            {"intent": {"componentsAbsent": [1]}},
        ]
        for body in cases:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    validate_contract({"schema": CONTRACT_SCHEMA, **body})

    def test_rejects_bad_gates(self):
        cases = [
            {"gates": []},
            {"gates": {"unknownGate": 1}},
            {"gates": {"pcbSchematicNetlistMatch": "true"}},
            {"gates": {"pcbSchematicNetlistMatch": 1}},
            {"gates": {"maxNewPcbViolations": "0"}},
            {"gates": {"maxPcbDrcViolations": True}},
            {"gates": {"maxPcbDrcViolations": -1}},
            {"gates": {"maxNewSchematicErrors": 1.5}},
            {"gates": {"maxNewSchematicWarnings": -2}},
            {"gates": {"allowedPcbRules": "safeClearance"}},
            {"gates": {"allowedSchematicRules": ["ok", 1]}},
        ]
        for body in cases:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    validate_contract({"schema": CONTRACT_SCHEMA, **body})

    def test_accepts_valid_full_contract(self):
        contract = make_contract(mini_snapshot(), contract_id="cid", title="t", description="d")
        out = validate_contract(contract)
        self.assertEqual(out, contract)
        self.assertEqual(out["gates"]["allowedPcbRules"], [])

    def test_defaults_are_not_shared_between_contracts(self):
        a = validate_contract({"schema": CONTRACT_SCHEMA})
        b = validate_contract({"schema": CONTRACT_SCHEMA})
        a["gates"]["allowedPcbRules"].append("safeClearance")
        self.assertEqual(b["gates"]["allowedPcbRules"], [])
        self.assertEqual(DEFAULT_GATES["allowedPcbRules"], [])

    def test_load_contracts_shipped_with_demo(self):
        minimal = load_contract(demo("quickstart-minimal.json"))
        self.assertEqual(minimal["id"], "quickstart-minimal")
        self.assertFalse(minimal["gates"]["pcbSchematicNetlistMatch"])
        self.assertEqual(minimal["gates"]["maxNewPcbViolations"], 0)
        strict = load_contract(demo("quickstart-import-strict.json"))
        self.assertEqual(strict["gates"]["pcbSchematicNetlistMatch"], True)
        self.assertEqual(strict["gates"]["maxPcbDrcViolations"], 0)
        accepted = load_contract(demo("quickstart-import-accepted.json"))
        self.assertEqual(accepted["gates"]["maxPcbDrcViolations"], 11)
        self.assertEqual(accepted["gates"]["allowedPcbRules"], ["safeClearance", "Common"])


if __name__ == "__main__":
    unittest.main()
