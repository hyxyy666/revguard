"""Gate: 回归门禁 — 对比基线快照与候选快照，按合同逐项判定 PASS / FAIL。"""

from __future__ import annotations

from .contract import validate_contract
from .snapshot import component_map, net_map, pin_net_map

GATE_SCHEMA = "revguard.gate/1"


def _pcb_total(drc):
    drc = drc or {}
    return max(int(drc.get("totalCount") or 0), len(drc.get("violations") or []))


def _pcb_sigs(drc, allowed_rules=()):
    allowed = set(allowed_rules or [])
    sigs = {}
    for v in (drc or {}).get("violations") or []:
        rule = v.get("ruleName") or ""
        if rule in allowed:
            continue
        sig = (rule, v.get("errorType") or "", v.get("obj1") or "", v.get("obj2") or "")
        sigs[sig] = v
    return sigs


def _sch_sigs(drc, allowed_rules=()):
    allowed = set(allowed_rules or [])
    sigs = {}
    for v in (drc or {}).get("violations") or []:
        rule = v.get("rule") or ""
        if rule in allowed:
            continue
        sig = (v.get("type") or "", rule, tuple(v.get("objects") or []))
        sigs[sig] = v
    return sigs


def _describe_pin_move(cand_pin_map, pins):
    moved = {}
    for pin in pins:
        net = cand_pin_map.get(pin)
        key = net if net is not None else "（未连接）"
        moved.setdefault(key, []).append(pin)
    parts = []
    for net, plist in sorted(moved.items()):
        parts.append(f"{', '.join(plist[:6])}{'…' if len(plist) > 6 else ''} → {net}")
    return "；".join(parts[:4])


def evaluate(contract, baseline, candidate):
    """Evaluate the candidate snapshot against baseline under contract."""
    contract = validate_contract(contract)
    checks = []
    base_comps = component_map(baseline)
    cand_comps = component_map(candidate)
    base_nets = net_map(baseline)
    cand_nets = net_map(candidate)
    base_pin = pin_net_map(baseline)
    cand_pin = pin_net_map(candidate)

    def add(check_id, kind, title, ok, message, expected=None, actual=None):
        checks.append({
            "id": check_id,
            "kind": kind,
            "title": title,
            "status": "PASS" if ok else "FAIL",
            "message": message,
            "expected": expected,
            "actual": actual,
        })

    # ---- preserve.nets -----------------------------------------------------
    for name, spec in contract["preserve"]["nets"].items():
        base_pins = set(base_nets.get(name) or [])
        spec_pins = spec.get("pins")
        required = set(spec_pins) if spec_pins is not None else set(base_pins)
        cand_pins = set(cand_nets.get(name) or [])
        allow_add = bool(spec.get("allowAdd"))
        allow_remove = bool(spec.get("allowRemove"))
        problems = []
        if name not in cand_nets and (required or base_pins):
            problems.append("网络消失")
        missing = sorted(required - cand_pins) if not allow_remove else []
        if missing:
            problems.append(f"引脚离开该网络: {', '.join(missing[:10])}"
                            + (f" 等 {len(missing)} 个" if len(missing) > 10 else ""))
        extras = sorted(cand_pins - base_pins)
        if extras and not allow_add:
            problems.append(f"未授权新增引脚: {', '.join(extras[:10])}"
                            + (f" 等 {len(extras)} 个" if len(extras) > 10 else ""))
        ok = not problems
        if ok:
            msg = f"网络 {name}：基线 {len(base_pins)} 引脚"
            if extras and allow_add:
                msg += f"，+{len(extras)} 新增引脚（已授权 allowAdd）"
            if missing:
                msg += f"，{len(missing)} 引脚离开（已授权 allowRemove）"
            msg += " 保持不变"
        else:
            msg = f"网络 {name}：" + "；".join(problems)
            moves = sorted(set(missing) | (set(extras) if not allow_add else set()))
            if moves:
                moved_desc = _describe_pin_move(cand_pin, moves)
                if moved_desc:
                    msg += f"（候选实际：{moved_desc}）"
        add(f"preserve.net.{name}", "preserve.net", f"保留网络 {name}", ok, msg,
            expected={"pins": sorted(required), "allowAdd": allow_add, "allowRemove": allow_remove},
            actual={"pins": sorted(cand_pins)})

    # ---- preserve.components ----------------------------------------------
    for ref in contract["preserve"]["components"]:
        ok = ref in cand_comps
        msg = (f"器件 {ref} 存在（{cand_comps[ref].get('deviceName') or '?'}）" if ok
               else f"器件 {ref} 在候选原理图网表中缺失")
        add(f"preserve.component.{ref}", "preserve.component", f"保留器件 {ref}", ok, msg,
            expected="present", actual="present" if ok else "missing")

    # ---- preserve.footprints ----------------------------------------------
    for ref, fp in contract["preserve"]["footprints"].items():
        cand = cand_comps.get(ref)
        actual_fp = (cand or {}).get("footprintName") or ""
        ok = cand is not None and actual_fp == fp
        msg = (f"器件 {ref} 封装保持 {fp}" if ok else
               (f"器件 {ref} 缺失" if cand is None else f"器件 {ref} 封装被改：期望 {fp}，实际 {actual_fp or '（空）'}"))
        add(f"preserve.footprint.{ref}", "preserve.footprint", f"保留封装 {ref}", ok, msg,
            expected=fp, actual=actual_fp)

    # ---- preserve.bomParts ------------------------------------------------
    for ref, part in contract["preserve"]["bomParts"].items():
        cand = cand_comps.get(ref)
        actual_part = (cand or {}).get("supplierPart") or ""
        ok = cand is not None and actual_part == part
        msg = (f"器件 {ref} 料号保持 {part}" if ok else
               (f"器件 {ref} 缺失" if cand is None else f"器件 {ref} 料号被改：期望 {part}，实际 {actual_part or '（空）'}"))
        add(f"preserve.bomPart.{ref}", "preserve.bomPart", f"保留料号 {ref}", ok, msg,
            expected=part, actual=actual_part)

    # ---- intent -----------------------------------------------------------
    for name, spec in (contract["intent"].get("nets") or {}).items():
        spec = spec or {}
        for pin in spec.get("requirePins") or []:
            actual_net = cand_pin.get(pin)
            ok = actual_net == name
            msg = (f"{pin} 已连接到 {name}" if ok else
                   f"{pin} 应在网络 {name}，实际在 {actual_net or '（未连接）'}")
            add(f"intent.net.{name}.require.{pin}", "intent.net", f"意图：{pin} 接入 {name}", ok, msg,
                expected=name, actual=actual_net)
        for pin in spec.get("forbidPins") or []:
            actual_net = cand_pin.get(pin)
            ok = actual_net != name
            msg = (f"{pin} 不在网络 {name} 上（当前 {actual_net or '未连接'}）" if ok else
                   f"{pin} 不应连接到 {name}，但仍在该网络上")
            add(f"intent.net.{name}.forbid.{pin}", "intent.net", f"意图：{pin} 不接 {name}", ok, msg,
                expected=f"not {name}", actual=actual_net)
    intent = contract.get("intent") or {}
    for ref in intent.get("componentsPresent") or []:
        ok = ref in cand_comps
        add(f"intent.present.{ref}", "intent.component", f"意图：新增/存在器件 {ref}", ok,
            f"器件 {ref} 存在" if ok else f"器件 {ref} 在候选网表中不存在", expected="present",
            actual="present" if ok else "missing")
    for ref in intent.get("componentsAbsent") or []:
        ok = ref not in cand_comps
        add(f"intent.absent.{ref}", "intent.component", f"意图：移除器件 {ref}", ok,
            f"器件 {ref} 已移除" if ok else f"器件 {ref} 仍然存在", expected="absent",
            actual="present" if not ok else "absent")

    # ---- gates ------------------------------------------------------------
    gates = contract.get("gates") or {}
    base_pcb_drc = (baseline.get("pcb") or {}).get("drc") or {}
    cand_pcb_drc = (candidate.get("pcb") or {}).get("drc") or {}
    base_sch_drc = (baseline.get("schematic") or {}).get("drc") or {}
    cand_sch_drc = (candidate.get("schematic") or {}).get("drc") or {}

    if gates.get("pcbSchematicNetlistMatch"):
        cons = candidate.get("consistency") or {}
        diffs = cons.get("differences") or []
        ok = bool(cons.get("match"))
        if ok:
            msg = "PCB 网表与原理图网表一致"
        else:
            sample = "; ".join(
                f"{d.get('pin')}: 原理图={d.get('schematicNet') or '未连接'} / PCB={d.get('pcbNet') or '未连接'}"
                for d in diffs[:4]
            )
            msg = f"PCB 与原理图网表不一致（{len(diffs)} 处引脚级差异）" + (f"：{sample}" + ("…" if len(diffs) > 4 else "") if sample else "")
        add("gate.pcbSchematicNetlistMatch", "gate", "PCB 与原理图网表一致", ok, msg,
            expected="match", actual={"match": bool(cons.get("match")), "differenceCount": len(diffs)})

    if gates.get("maxNewPcbViolations") is not None:
        base_sigs = _pcb_sigs(base_pcb_drc, gates.get("allowedPcbRules"))
        cand_sigs = _pcb_sigs(cand_pcb_drc, gates.get("allowedPcbRules"))
        new = [cand_sigs[s] for s in cand_sigs if s not in base_sigs]
        cap = int(gates["maxNewPcbViolations"])
        ok = len(new) <= cap
        if ok:
            msg = f"新增 PCB DRC 违规 {len(new)} 条（上限 {cap}）"
        else:
            details = "; ".join(f"[{v.get('ruleName')}/{v.get('errorType')}] {v.get('explanation')[:80]}" for v in new[:3])
            msg = f"新增 PCB DRC 违规 {len(new)} 条，超过上限 {cap}：{details}"
        add("gate.maxNewPcbViolations", "gate", "不引入新的 PCB DRC 违规", ok, msg,
            expected={"maxNew": cap}, actual={"newViolations": new})

    if gates.get("maxPcbDrcViolations") is not None:
        total = _pcb_total(cand_pcb_drc)
        cap = int(gates["maxPcbDrcViolations"])
        ok = total <= cap
        add("gate.maxPcbDrcViolations", "gate", f"PCB DRC 违规总数 ≤ {cap}", ok,
            f"候选 PCB DRC 违规总数 {total}（上限 {cap}）", expected={"max": cap}, actual={"total": total})

    if gates.get("maxNewSchematicErrors") is not None:
        base_sigs = _sch_sigs(base_sch_drc, gates.get("allowedSchematicRules"))
        cand_sigs = _sch_sigs(cand_sch_drc, gates.get("allowedSchematicRules"))
        new = [v for s, v in cand_sigs.items() if s not in base_sigs and (v.get("type") or "").lower() in ("error", "fatalerror", "fatal")]
        cap = int(gates["maxNewSchematicErrors"])
        ok = len(new) <= cap
        if ok:
            msg = f"新增原理图 DRC error {len(new)} 条（上限 {cap}）"
        else:
            details = "; ".join(f"[{v.get('type')}/{v.get('rule')}] 涉及 {', '.join((v.get('objects') or [])[:4])}" for v in new[:3])
            msg = f"新增原理图 DRC error {len(new)} 条，超过上限 {cap}：{details}"
        add("gate.maxNewSchematicErrors", "gate", "不引入新的原理图 DRC 错误", ok, msg,
            expected={"maxNew": cap}, actual={"newErrors": new})

    if gates.get("maxNewSchematicWarnings") is not None:
        base_sigs = _sch_sigs(base_sch_drc, gates.get("allowedSchematicRules"))
        cand_sigs = _sch_sigs(cand_sch_drc, gates.get("allowedSchematicRules"))
        new = [v for s, v in cand_sigs.items() if s not in base_sigs and (v.get("type") or "").lower() == "warn"]
        cap = int(gates["maxNewSchematicWarnings"])
        ok = len(new) <= cap
        add("gate.maxNewSchematicWarnings", "gate", "不引入新的原理图 DRC 警告", ok,
            f"新增原理图 DRC 警告 {len(new)} 条（上限 {cap}）", expected={"maxNew": cap}, actual={"newWarnings": new})

    failed = [c for c in checks if c["status"] == "FAIL"]
    verdict = "FAIL" if failed else "PASS"
    result = {
        "schema": GATE_SCHEMA,
        "verdict": verdict,
        "checkedAt": candidate.get("createdAt"),
        "contract": {"id": contract["id"], "title": contract.get("title", "")},
        "summary": {"total": len(checks), "passed": len(checks) - len(failed), "failed": len(failed)},
        "checks": checks,
        "diff": diff_snapshots(baseline, candidate),
        "baseline": {
            "createdAt": baseline.get("createdAt"),
            "project": (baseline.get("project") or {}).get("name"),
            "nets": len(base_nets),
            "components": len(base_comps),
            "pcbDrc": {"state": base_pcb_drc.get("state"), "totalCount": _pcb_total(base_pcb_drc)},
            "schematicDrc": {"errors": base_sch_drc.get("errors", 0), "warnings": base_sch_drc.get("warnings", 0)},
            "pcbMatchesSchematic": bool((baseline.get("consistency") or {}).get("match")),
        },
        "candidate": {
            "createdAt": candidate.get("createdAt"),
            "project": (candidate.get("project") or {}).get("name"),
            "nets": len(cand_nets),
            "components": len(cand_comps),
            "pcbDrc": {"state": cand_pcb_drc.get("state"), "totalCount": _pcb_total(cand_pcb_drc)},
            "schematicDrc": {"errors": cand_sch_drc.get("errors", 0), "warnings": cand_sch_drc.get("warnings", 0)},
            "pcbMatchesSchematic": bool((candidate.get("consistency") or {}).get("match")),
        },
    }
    return result


# --------------------------------------------------------------------- diff

def diff_snapshots(baseline, candidate):
    """Human/machine diff of two snapshots (schematic netlist + PCB + DRC)."""
    base_nets = net_map(baseline)
    cand_nets = net_map(candidate)
    nets = {"added": [], "removed": [], "changed": []}
    for name in sorted(set(cand_nets) - set(base_nets)):
        nets["added"].append({"name": name, "pins": cand_nets[name]})
    for name in sorted(set(base_nets) - set(cand_nets)):
        nets["removed"].append({"name": name, "pins": base_nets[name]})
    for name in sorted(set(base_nets) & set(cand_nets)):
        a, b = set(base_nets[name]), set(cand_nets[name])
        if a != b:
            nets["changed"].append({
                "name": name,
                "addedPins": sorted(b - a),
                "removedPins": sorted(a - b),
            })

    base_comps = component_map(baseline)
    cand_comps = component_map(candidate)
    comps = {"added": [], "removed": [], "changed": []}
    for ref in sorted(set(cand_comps) - set(base_comps)):
        comps["added"].append({"designator": ref, "deviceName": cand_comps[ref].get("deviceName")})
    for ref in sorted(set(base_comps) - set(cand_comps)):
        comps["removed"].append({"designator": ref, "deviceName": base_comps[ref].get("deviceName")})
    for ref in sorted(set(base_comps) & set(cand_comps)):
        a, b = base_comps[ref], cand_comps[ref]
        changes = {}
        for field in ("deviceName", "footprintName", "supplierPart", "manufacturerPart", "manufacturer"):
            if (a.get(field) or "") != (b.get(field) or ""):
                changes[field] = {"from": a.get(field) or "", "to": b.get(field) or ""}
        if changes:
            comps["changed"].append({"designator": ref, "changes": changes})

    base_pcb_drc = (baseline.get("pcb") or {}).get("drc") or {}
    cand_pcb_drc = (candidate.get("pcb") or {}).get("drc") or {}
    base_sigs = _pcb_sigs(base_pcb_drc)
    cand_sigs = _pcb_sigs(cand_pcb_drc)
    pcb_new = [cand_sigs[s] for s in cand_sigs if s not in base_sigs]
    pcb_fixed = [base_sigs[s] for s in base_sigs if s not in cand_sigs]

    base_sch = (baseline.get("schematic") or {}).get("drc") or {}
    cand_sch = (candidate.get("schematic") or {}).get("drc") or {}
    base_ss = _sch_sigs(base_sch)
    cand_ss = _sch_sigs(cand_sch)
    sch_new = [cand_ss[s] for s in cand_ss if s not in base_ss]
    sch_fixed = [base_ss[s] for s in base_ss if s not in cand_ss]

    return {
        "nets": nets,
        "components": comps,
        "pcbDrc": {
            "before": {"state": base_pcb_drc.get("state"), "totalCount": _pcb_total(base_pcb_drc)},
            "after": {"state": cand_pcb_drc.get("state"), "totalCount": _pcb_total(cand_pcb_drc)},
            "newViolations": pcb_new,
            "fixedViolations": pcb_fixed,
        },
        "schematicDrc": {
            "before": {"errors": base_sch.get("errors", 0), "warnings": base_sch.get("warnings", 0)},
            "after": {"errors": cand_sch.get("errors", 0), "warnings": cand_sch.get("warnings", 0)},
            "newViolations": sch_new,
            "fixedViolations": sch_fixed,
        },
        "consistency": {
            "before": bool((baseline.get("consistency") or {}).get("match")),
            "after": bool((candidate.get("consistency") or {}).get("match")),
            "candidateDifferences": ((candidate.get("consistency") or {}).get("differences") or [])[:50],
        },
    }
