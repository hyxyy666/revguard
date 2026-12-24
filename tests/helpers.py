"""Shared test paths and tiny fixture builders."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEMO = ROOT / "examples" / "demo"
PROJECTS = ROOT / "examples" / "project"


def demo(name):
    return DEMO / name


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def mini_snapshot(*, comps=None, nets=None, pcb_drc=None, sch_drc=None, match=True):
    """Small synthetic normalized snapshot for gate unit tests."""
    comps = comps if comps is not None else {
        "R1": {"designator": "R1", "deviceName": "R-1k", "footprintName": "R0603",
               "supplierPart": "C1", "manufacturerPart": "M1", "manufacturer": "M",
               "uniqueId": "u1", "pins": []},
        "R2": {"designator": "R2", "deviceName": "R-1k", "footprintName": "R0603",
               "supplierPart": "C1", "manufacturerPart": "M1", "manufacturer": "M",
               "uniqueId": "u2", "pins": []},
    }
    nets = nets if nets is not None else {
        "VCC": ["R1.1", "R2.1"],
        "GND": ["R1.2", "R2.2"],
    }
    return {
        "schema": "revguard.snapshot/1",
        "createdAt": "2026-01-01T00:00:00+08:00",
        "tool": {"name": "revguard", "version": "test"},
        "project": {"name": "mini", "uuid": "mini-uuid"},
        "warnings": [],
        "schematic": {
            "pageCount": 1,
            "canvasComponentCount": len(comps),
            "components": comps,
            "nets": nets,
            "drc": sch_drc or {"broken": False, "total": 0, "errors": 0, "warnings": 0, "violations": []},
        },
        "pcb": {
            "pcbCount": 1,
            "components": {},
            "nets": {},
            "drc": pcb_drc or {"broken": False, "state": "passed", "totalCount": 0, "failedItems": 0, "violations": []},
        },
        "consistency": {"match": match, "differences": []},
    }


def mini_contract(**overrides):
    base = {
        "schema": "revguard.contract/1",
        "id": "mini",
        "title": "mini",
        "preserve": {"nets": {}, "components": [], "footprints": {}, "bomParts": {}},
        "intent": {"nets": {}, "componentsPresent": [], "componentsAbsent": []},
        "gates": {
            "pcbSchematicNetlistMatch": False,
            "maxPcbDrcViolations": None,
            "maxNewPcbViolations": 0,
            "maxNewSchematicErrors": 0,
            "maxNewSchematicWarnings": None,
            "allowedPcbRules": [],
            "allowedSchematicRules": [],
        },
    }
    base.update(overrides)
    return base
