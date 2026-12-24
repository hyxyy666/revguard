"""Contract: 改板合同 — 把「改板需求」写成机器可校验的 JSON。"""

from __future__ import annotations

import copy
import json

CONTRACT_SCHEMA = "revguard.contract/1"

DEFAULT_GATES = {
    "pcbSchematicNetlistMatch": None,
    "maxPcbDrcViolations": None,
    "maxNewPcbViolations": 0,
    "maxNewSchematicErrors": 0,
    "maxNewSchematicWarnings": None,
    "allowedPcbRules": [],
    "allowedSchematicRules": [],
}


def make_contract(snapshot, *, title="", contract_id=None, description="",
                  allow_change_nets=None, allow_change_refs=None,
                  enable_pcb_match=None, gates=None):
    """Build a contract from a baseline snapshot.

    Default policy = "最小改板":
      * 所有原理图网络的全部引脚保持不变（allowAdd/allowRemove = false）
      * 所有网表器件必须存在、封装与 BOM 料号不变
      * 不允许新增 PCB DRC 违规 / 新增原理图 DRC error
    Stricter or looser rules can then be edited in the JSON, or given via args.
    """
    allow_nets = set(allow_change_nets or [])
    allow_refs = set(allow_change_refs or [])
    sch = snapshot.get("schematic") or {}
    comps = sch.get("components") or {}
    nets = sch.get("nets") or {}

    preserve_nets = {}
    for name in sorted(nets):
        if name in allow_nets:
            continue
        preserve_nets[name] = {
            "pins": list(nets[name]),
            "allowAdd": False,
            "allowRemove": False,
        }

    preserve_components = sorted(r for r in comps if r not in allow_refs)
    footprints = {
        r: comps[r].get("footprintName") or ""
        for r in preserve_components
        if (comps[r].get("footprintName") or "")
    }
    bom_parts = {
        r: comps[r].get("supplierPart") or ""
        for r in preserve_components
        if (comps[r].get("supplierPart") or "")
    }

    if enable_pcb_match is None:
        enable_pcb_match = bool((snapshot.get("consistency") or {}).get("match"))

    g = copy.deepcopy(DEFAULT_GATES)
    g["pcbSchematicNetlistMatch"] = enable_pcb_match
    if gates:
        g.update(gates)

    cid = contract_id or ("contract-" + (snapshot.get("project", {}).get("name") or "project"))
    return {
        "schema": CONTRACT_SCHEMA,
        "id": cid,
        "title": title or "最小改板：保持基线网表/封装/BOM/DRC 不变",
        "description": description,
        "version": 1,
        "baseline": {
            "capturedAt": snapshot.get("createdAt"),
            "project": (snapshot.get("project") or {}).get("name"),
        },
        "preserve": {
            "nets": preserve_nets,
            "components": preserve_components,
            "footprints": footprints,
            "bomParts": bom_parts,
        },
        "intent": {
            "nets": {},
            "componentsPresent": [],
            "componentsAbsent": [],
        },
        "gates": g,
    }


def validate_contract(contract):
    """Raise ValueError on obviously malformed contracts; return normalized copy."""
    if not isinstance(contract, dict):
        raise ValueError("contract 必须是 JSON 对象")
    if contract.get("schema") != CONTRACT_SCHEMA:
        raise ValueError(f"contract.schema 应为 {CONTRACT_SCHEMA!r}，实际为 {contract.get('schema')!r}")
    out = copy.deepcopy(contract)
    out.setdefault("id", "contract")
    out.setdefault("title", "")
    out.setdefault("preserve", {})
    out["preserve"].setdefault("nets", {})
    out["preserve"].setdefault("components", [])
    out["preserve"].setdefault("footprints", {})
    out["preserve"].setdefault("bomParts", {})
    out.setdefault("intent", {})
    out["intent"].setdefault("nets", {})
    out["intent"].setdefault("componentsPresent", [])
    out["intent"].setdefault("componentsAbsent", [])
    out.setdefault("gates", {})
    for key, val in DEFAULT_GATES.items():
        out["gates"].setdefault(key, val)
    for name, spec in out["preserve"]["nets"].items():
        if isinstance(spec, list):
            out["preserve"]["nets"][name] = {"pins": list(spec)}
        elif not isinstance(spec, dict):
            raise ValueError(f"preserve.nets[{name!r}] 应为对象或引脚数组")
        out["preserve"]["nets"][name].setdefault("allowAdd", False)
        out["preserve"]["nets"][name].setdefault("allowRemove", False)
    return out


def load_contract(path):
    with open(path, encoding="utf-8") as handle:
        return validate_contract(json.load(handle))
