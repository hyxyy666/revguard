"""Offline tests for snapshot normalization (no 嘉立创EDA needed)."""

from __future__ import annotations

import unittest

from tests.helpers import demo, load

from revguard.snapshot import (
    _consistency,
    _pcb_drc,
    _sch_drc,
    load_json,
    normalize,
    parse_netlist,
    parse_pcb,
    snapshot_brief,
)


class ParseNetlistTests(unittest.TestCase):
    def test_parse_netlist_basic(self):
        raw = {
            "components": {
                "uid-1": {
                    "props": {"Designator": "R1", "DeviceName": "RES-1K", "FootprintName": "R0603",
                              "Supplier Part": "C1234", "Manufacturer Part": "MFR1", "Manufacturer": "YAGEO"},
                    "pinInfoMap": {
                        "1": {"number": "1", "name": "~", "net": "VCC"},
                        "2": {"number": "2", "name": "~", "net": "GND"},
                    },
                },
                "uid-2": {
                    "props": {"Designator": "C1", "DeviceName": "CAP-100n"},
                    "pinInfoMap": {"1": {"number": "1", "name": "1", "net": "VCC"}},
                },
            }
        }
        comps, nets = parse_netlist(raw)
        self.assertEqual(sorted(comps), ["C1", "R1"])
        self.assertEqual(comps["R1"]["supplierPart"], "C1234")
        self.assertEqual(comps["R1"]["footprintName"], "R0603")
        self.assertEqual(nets, {"GND": ["R1.2"], "VCC": ["C1.1", "R1.1"]})

    def test_parse_netlist_accepts_json_string_and_empty(self):
        self.assertEqual(parse_netlist(""), ({}, {}))
        self.assertEqual(parse_netlist(None), ({}, {}))
        text = '{"components": {"u": {"props": {"Designator": "D1"}, "pinInfoMap": {"1": {"number": 1, "net": "N1"}}}}}'
        comps, nets = parse_netlist(text)
        self.assertIn("D1", comps)
        self.assertEqual(comps["D1"]["pins"], [{"number": "1", "name": "", "net": "N1"}])
        self.assertEqual(nets, {"N1": ["D1.1"]})

    def test_parse_netlist_handles_duplicate_designator_and_missing_net(self):
        raw = {"components": {
            "a": {"props": {"Designator": "R1"}, "pinInfoMap": {"1": {"number": "1", "net": ""}}},
            "b": {"props": {"Designator": "R1"}, "pinInfoMap": {"1": {"number": "1", "net": "N"}}},
            "c": {"props": {}, "pinInfoMap": {}},
        }}
        comps, nets = parse_netlist(raw)
        self.assertEqual(list(comps), ["R1"])
        self.assertEqual(nets, {"N": ["R1.1"]})


class ParsePcbTests(unittest.TestCase):
    def test_parse_pcb(self):
        raw = {"components": [
            {"designator": "R1", "device": "RES-1K", "footprint": "R0603", "x": 1, "y": 2, "rotation": 0,
             "layer": "top", "addIntoBom": True,
             "pads": [{"padNumber": "1", "net": "VCC"}, {"padNumber": "2", "net": "GND"}]},
        ]}
        comps, nets = parse_pcb(raw)
        self.assertEqual(comps["R1"]["footprint"], "R0603")
        self.assertEqual(len(comps["R1"]["pads"]), 2)
        self.assertEqual(nets, {"GND": ["R1.2"], "VCC": ["R1.1"]})


class DrcNormalizationTests(unittest.TestCase):
    def test_sch_drc_from_list(self):
        out = _sch_drc([
            {"type": "Error", "rule": "R1", "primitives": [{"name": "U1"}, {"name": "P1"}]},
            {"type": "Warn", "rule": "W1", "primitives": []},
        ], None)
        self.assertFalse(out["broken"])
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["errors"], 1)
        self.assertEqual(out["warnings"], 1)
        self.assertEqual(out["violations"][0]["objects"], ["P1", "U1"])

    def test_sch_drc_from_dict_and_error_flag(self):
        out = _sch_drc({"total": 5, "errors": 2, "warnings": 3, "violations": []}, None)
        self.assertEqual((out["total"], out["errors"], out["warnings"]), (5, 2, 3))
        broken = _sch_drc(None, "boom")
        self.assertTrue(broken["broken"])
        self.assertEqual(broken["error"], "boom")

    def test_pcb_drc_from_dict(self):
        out = _pcb_drc({
            "state": "failed", "totalCount": 2, "failedItems": 2,
            "violations": [
                {"ruleName": "safeClearance", "errorType": "Safe Spacing", "explanation": "too close",
                 "obj1": "e1", "obj2": "e2", "obj1Type": "arc", "obj2Type": "track"},
                {"ruleName": "Common", "errorType": "No Connection", "explanation": "open", "obj1": "e3", "obj2": ""},
            ],
        }, None)
        self.assertEqual(out["state"], "failed")
        self.assertEqual(out["totalCount"], 2)
        self.assertEqual(out["violations"][0]["ruleName"], "safeClearance")
        self.assertEqual(out["violations"][1]["obj2"], "")

    def test_pcb_drc_broken(self):
        out = _pcb_drc(None, "failed")
        self.assertTrue(out["broken"])
        self.assertEqual(out["state"], "error")
        self.assertEqual(out["totalCount"], 0)


class NormalizeTests(unittest.TestCase):
    def test_normalize_end_to_end(self):
        raw = {
            "project": {"name": "demo", "uuid": "u-demo"},
            "warnings": ["w1"],
            "schematic": {
                "pages": [{"id": "p1"}],
                "canvasComponents": [{"designator": "R1"}],
                "netlist": {"components": {"u1": {
                    "props": {"Designator": "R1", "FootprintName": "R0603", "Supplier Part": "C1"},
                    "pinInfoMap": {"1": {"number": "1", "net": "VCC"}, "2": {"number": "2", "net": "GND"}},
                }}},
                "drc": [{"type": "Warn", "rule": "ATTR", "primitives": [{"name": "R1"}]}],
            },
            "pcb": {
                "pcbs": [{"id": "b1"}],
                "components": [{"designator": "R1", "footprint": "R0603",
                                "pads": [{"padNumber": "1", "net": "VCC"}, {"padNumber": "2", "net": "GND"}]}],
                "drc": {"state": "failed", "totalCount": 1,
                        "violations": [{"ruleName": "Common", "errorType": "No Connection", "obj1": "e1"}]},
            },
        }
        snap = normalize(raw)
        self.assertEqual(snap["schema"], "revguard.snapshot/1")
        self.assertEqual(snap["project"]["name"], "demo")
        self.assertEqual(snap["warnings"], ["w1"])
        self.assertEqual(snap["schematic"]["pageCount"], 1)
        self.assertEqual(snap["schematic"]["canvasComponentCount"], 1)
        self.assertEqual(snap["schematic"]["drc"]["warnings"], 1)
        self.assertEqual(snap["pcb"]["drc"]["totalCount"], 1)
        self.assertTrue(snap["consistency"]["match"])

    def test_consistency_detects_pin_differences(self):
        sch = {"VCC": ["R1.1"], "GND": ["R1.2"]}
        pcb = {"VCC": ["R1.2"], "GND": ["R1.1"]}
        out = _consistency(sch, pcb)
        self.assertFalse(out["match"])
        self.assertEqual({d["pin"] for d in out["differences"]}, {"R1.1", "R1.2"})


class DemoSampleTests(unittest.TestCase):
    def test_demo_snapshots_load_and_have_expected_shape(self):
        base = load(demo("quick-baseline.json"))
        fixed = load(demo("quick-fixed.snapshot.json"))
        self.assertEqual(base["project"]["name"], "quickstart")
        self.assertEqual(len(base["schematic"]["components"]), 33)
        self.assertEqual(len(base["schematic"]["nets"]), 16)
        self.assertFalse(base["consistency"]["match"])
        self.assertEqual(len(base["consistency"]["differences"]), 2)
        self.assertEqual(len(base["pcb"]["drc"]["violations"]), 1)
        self.assertTrue(fixed["consistency"]["match"])
        self.assertEqual(fixed["pcb"]["drc"]["totalCount"], 11)

    def test_snapshot_brief(self):
        brief = snapshot_brief(load(demo("quick-baseline.json")))
        self.assertEqual(brief["project"], "quickstart")
        self.assertEqual(brief["netlistComponents"], 33)
        self.assertEqual(brief["nets"], 16)
        self.assertFalse(brief["pcbMatchesSchematic"])
        self.assertEqual(brief["consistencyDifferences"], 2)
        self.assertEqual(brief["pcbDrc"]["totalCount"], 1)


class LoadJsonTests(unittest.TestCase):
    def test_load_json_roundtrip(self):
        data = load_json(demo("quick-baseline.json"))
        self.assertIsInstance(data, dict)


if __name__ == "__main__":
    unittest.main()
