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


def _fail(path, expected, value):
    shown = repr(value)
    if len(shown) > 80:
        shown = shown[:77] + "..."
    raise ValueError(f"{path} 应为 {expected}，实际为 {shown}")


def _check_str(value, path):
    if not isinstance(value, str):
        _fail(path, "字符串", value)


def _check_str_list(value, path):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        _fail(path, "字符串数组", value)


def _check_bool(value, path, *, allow_none=False):
    if value is None and allow_none:
        return
    if not isinstance(value, bool):
        _fail(path, "布尔值 true/false" + (" 或 null" if allow_none else ""), value)


def _check_non_negative_int(value, path, *, allow_none=False):
    if value is None and allow_none:
        return
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        _fail(path, "非负整数" + (" 或 null" if allow_none else ""), value)


def validate_contract(contract):
    """Raise ValueError on malformed contracts; return a normalized copy.

    Validation happens when loading (CLI / MCP / evaluate), so a hand-edited
    contract with a wrong gate threshold fails fast with a path-specific
    message instead of blowing up mid-evaluation or silently changing meaning.
    """
    if not isinstance(contract, dict):
        raise ValueError("contract 必须是 JSON 对象")
    if contract.get("schema") != CONTRACT_SCHEMA:
        raise ValueError(f"contract.schema 应为 {CONTRACT_SCHEMA!r}，实际为 {contract.get('schema')!r}")
    out = copy.deepcopy(contract)

    for key in ("id", "title", "description"):
        if key in out:
            _check_str(out[key], key)
    if "version" in out:
        if isinstance(out["version"], bool) or not isinstance(out["version"], int) or out["version"] < 1:
            _fail("version", "正整数", out["version"])
    if "baseline" in out:
        baseline = out["baseline"]
        if not isinstance(baseline, dict):
            _fail("baseline", "JSON 对象", baseline)
        for key in ("capturedAt", "project"):
            if key in baseline and baseline[key] is not None and not isinstance(baseline[key], str):
                _fail(f"baseline.{key}", "字符串或 null", baseline[key])

    out.setdefault("id", "contract")
    out.setdefault("title", "")
    out.setdefault("description", "")
    preserve = out.setdefault("preserve", {})
    if not isinstance(preserve, dict):
        _fail("preserve", "JSON 对象", preserve)
    preserve.setdefault("nets", {})
    preserve.setdefault("components", [])
    preserve.setdefault("footprints", {})
    preserve.setdefault("bomParts", {})
    if not isinstance(preserve["nets"], dict):
        _fail("preserve.nets", "JSON 对象", preserve["nets"])
    for name, spec in preserve["nets"].items():
        if not isinstance(name, str):
            _fail("preserve.nets 的网络名", "字符串", name)
        if isinstance(spec, list):
            _check_str_list(spec, f"preserve.nets[{name!r}].pins")
            spec = {"pins": list(spec)}
            preserve["nets"][name] = spec
        elif not isinstance(spec, dict):
            _fail(f"preserve.nets[{name!r}]", "对象或引脚数组", spec)
        if spec.get("pins") is not None:
            _check_str_list(spec["pins"], f"preserve.nets[{name!r}].pins")
        for flag in ("allowAdd", "allowRemove"):
            if flag in spec:
                _check_bool(spec[flag], f"preserve.nets[{name!r}].{flag}")
            else:
                spec[flag] = False
    _check_str_list(preserve["components"], "preserve.components")
    for key in ("footprints", "bomParts"):
        mapping = preserve[key]
        if not isinstance(mapping, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in mapping.items()):
            _fail(f"preserve.{key}", "字符串→字符串的对象", mapping)

    intent = out.setdefault("intent", {})
    if not isinstance(intent, dict):
        _fail("intent", "JSON 对象", intent)
    intent.setdefault("nets", {})
    intent.setdefault("componentsPresent", [])
    intent.setdefault("componentsAbsent", [])
    if not isinstance(intent["nets"], dict):
        _fail("intent.nets", "JSON 对象", intent["nets"])
    for name, spec in intent["nets"].items():
        if not isinstance(name, str):
            _fail("intent.nets 的网络名", "字符串", name)
        if not isinstance(spec, dict):
            _fail(f"intent.nets[{name!r}]", "JSON 对象", spec)
        for key in ("requirePins", "forbidPins"):
            if spec.get(key) is not None:
                _check_str_list(spec[key], f"intent.nets[{name!r}].{key}")
    _check_str_list(intent["componentsPresent"], "intent.componentsPresent")
    _check_str_list(intent["componentsAbsent"], "intent.componentsAbsent")

    gates = out.setdefault("gates", {})
    if not isinstance(gates, dict):
        _fail("gates", "JSON 对象", gates)
    unknown = sorted(set(gates) - set(DEFAULT_GATES))
    if unknown:
        raise ValueError("gates 含未知键: " + ", ".join(map(str, unknown)))
    for key, val in DEFAULT_GATES.items():
        if key not in gates:
            gates[key] = copy.deepcopy(val)
    _check_bool(gates["pcbSchematicNetlistMatch"], "gates.pcbSchematicNetlistMatch", allow_none=True)
    for key in ("maxPcbDrcViolations", "maxNewPcbViolations", "maxNewSchematicErrors", "maxNewSchematicWarnings"):
        _check_non_negative_int(gates[key], f"gates.{key}", allow_none=True)
    _check_str_list(gates["allowedPcbRules"], "gates.allowedPcbRules")
    _check_str_list(gates["allowedSchematicRules"], "gates.allowedSchematicRules")
    return out


def load_contract(path):
    with open(path, encoding="utf-8") as handle:
        return validate_contract(json.load(handle))
