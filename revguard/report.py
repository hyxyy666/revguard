"""Markdown report rendering for gate results and diffs."""

from __future__ import annotations

from .gate import _pcb_total


def _yes(v):
    return "是" if v else "否"


def _fmt_drc(before, after, unit="条"):
    return f"{before} → {after}{unit}"


def render_report(result, contract=None):
    lines = []
    verdict = result.get("verdict", "?")
    badge = "✅ **PASS**（允许提交 / 允许应用）" if verdict == "PASS" else "❌ **FAIL**（拦截：候选板存在未授权改动或回归）"
    lines.append("# RevGuard 改板验证报告")
    lines.append("")
    lines.append(f"- 结论：{badge}")
    contract_info = result.get("contract") or {}
    lines.append(f"- 合同：`{contract_info.get('id', '')}` — {contract_info.get('title', '')}")
    base = result.get("baseline") or {}
    cand = result.get("candidate") or {}
    lines.append(f"- 基线：{base.get('project') or '?'}（快照 {base.get('createdAt') or '?'}，{base.get('components')} 器件 / {base.get('nets')} 网络）")
    lines.append(f"- 候选：{cand.get('project') or '?'}（快照 {cand.get('createdAt') or '?'}，{cand.get('components')} 器件 / {cand.get('nets')} 网络）")
    summ = result.get("summary") or {}
    lines.append(f"- 检查项：{summ.get('total', 0)} 项，通过 {summ.get('passed', 0)}，未通过 {summ.get('failed', 0)}")
    lines.append("")

    checks = result.get("checks") or []
    failed = [c for c in checks if c.get("status") != "PASS"]
    passed = [c for c in checks if c.get("status") == "PASS"]

    lines.append("## 一、未通过项")
    lines.append("")
    if not failed:
        lines.append("无。")
    else:
        lines.append("| 检查项 | 说明 |")
        lines.append("|---|---|")
        for c in failed:
            lines.append(f"| {c.get('title', c.get('id'))} | {str(c.get('message', '')).replace('|', '\\|')} |")
    lines.append("")

    lines.append("## 二、通过项")
    lines.append("")
    if not passed:
        lines.append("无。")
    else:
        for c in passed[:60]:
            lines.append(f"- ✔ {c.get('message', c.get('title', ''))}")
        if len(passed) > 60:
            lines.append(f"- …其余 {len(passed) - 60} 项通过（详见 JSON 结果）")
    lines.append("")

    diff = result.get("diff") or {}
    nets = diff.get("nets") or {}
    comps = diff.get("components") or {}
    lines.append("## 三、改动差异（原理图网表）")
    lines.append("")
    has_net_change = bool(nets.get("added") or nets.get("removed") or nets.get("changed"))
    if not has_net_change and not (comps.get("added") or comps.get("removed") or comps.get("changed")):
        lines.append("无任何网表 / 器件改动（候选与基线一致或仅物理层变化）。")
    else:
        if nets.get("added"):
            lines.append("- 新增网络：" + "、".join(f"{n['name']}({len(n['pins'])} 引脚)" for n in nets["added"][:20]))
        if nets.get("removed"):
            lines.append("- 移除网络：" + "、".join(f"{n['name']}({len(n['pins'])} 引脚)" for n in nets["removed"][:20]))
        if nets.get("changed"):
            lines.append("- 变化网络：")
            for n in nets["changed"][:20]:
                bits = []
                if n.get("addedPins"):
                    bits.append("新增 " + ", ".join(n["addedPins"][:10]))
                if n.get("removedPins"):
                    bits.append("移除 " + ", ".join(n["removedPins"][:10]))
                lines.append(f"  - `{n['name']}`：{'；'.join(bits)}")
        if comps.get("added"):
            lines.append("- 新增器件：" + "、".join(f"{c['designator']}({c.get('deviceName') or '?'})" for c in comps["added"][:20]))
        if comps.get("removed"):
            lines.append("- 移除器件：" + "、".join(f"{c['designator']}({c.get('deviceName') or '?'})" for c in comps["removed"][:20]))
        if comps.get("changed"):
            lines.append("- 属性变化器件：")
            for c in comps["changed"][:20]:
                parts = [f"{k}: {v['from']} → {v['to']}" for k, v in c.get("changes", {}).items()]
                lines.append(f"  - `{c['designator']}`：" + "；".join(parts))
    lines.append("")

    cons = (diff.get("consistency") or {})
    cdiff = cons.get("candidateDifferences") or []
    lines.append("## 四、PCB 与原理图网表一致性")
    lines.append("")
    lines.append(f"- 基线：{'一致' if cons.get('before') else '不一致'}；候选：{'一致' if cons.get('after') else '不一致'}"
                 + (f"（{len(cdiff)} 处引脚级差异）" if cdiff else ""))
    for d in cdiff[:12]:
        lines.append(f"  - `{d.get('pin')}`：原理图 `{d.get('schematicNet') or '未连接'}` / PCB `{d.get('pcbNet') or '未连接'}`")
    if len(cdiff) > 12:
        lines.append(f"  - …其余 {len(cdiff) - 12} 处（见 JSON）")
    lines.append("")

    pcb = diff.get("pcbDrc") or {}
    sch = diff.get("schematicDrc") or {}
    lines.append("## 五、DRC 对比")
    lines.append("")
    pb, pa = pcb.get("before") or {}, pcb.get("after") or {}
    lines.append(f"- PCB DRC：{pb.get('state')}/{pb.get('totalCount')} → {pa.get('state')}/{pa.get('totalCount')}；"
                 f"新增 {len(pcb.get('newViolations') or [])} 条，修复 {len(pcb.get('fixedViolations') or [])} 条")
    for v in (pcb.get("newViolations") or [])[:8]:
        lines.append(f"  - 新增：[{v.get('ruleName')}/{v.get('errorType')}] {v.get('explanation', '')[:120]}")
    for v in (pcb.get("fixedViolations") or [])[:8]:
        lines.append(f"  - 修复：[{v.get('ruleName')}/{v.get('errorType')}] {v.get('explanation', '')[:120]}")
    sb, sa = sch.get("before") or {}, sch.get("after") or {}
    lines.append(f"- 原理图 DRC：error {sb.get('errors', 0)} → {sa.get('errors', 0)}，warn {sb.get('warnings', 0)} → {sa.get('warnings', 0)}；"
                 f"新增 {len(sch.get('newViolations') or [])} 条，消失 {len(sch.get('fixedViolations') or [])} 条")
    for v in (sch.get("newViolations") or [])[:8]:
        lines.append(f"  - 新增：[{v.get('type')}/{v.get('rule')}] 涉及 {', '.join((v.get('objects') or [])[:6])}")
    lines.append("")
    lines.append("---")
    lines.append("*本报告由 RevGuard 改板守门员生成；判定只基于快照对比与合同，不替代人工电气评审与实测。*")
    return "\n".join(lines) + "\n"


def render_diff_text(diff):
    """Short plain-text diff (for `revguard diff`)."""
    lines = []
    nets = diff.get("nets") or {}
    comps = diff.get("components") or {}
    lines.append("== 原理图网表差异 ==")
    for key, label in (("added", "新增网络"), ("removed", "移除网络")):
        for n in nets.get(key) or []:
            lines.append(f"{label}: {n['name']} ({', '.join(n['pins'][:12])}{'…' if len(n['pins']) > 12 else ''})")
    for n in nets.get("changed") or []:
        bits = []
        if n.get("addedPins"):
            bits.append("+" + ", ".join(n["addedPins"][:12]))
        if n.get("removedPins"):
            bits.append("-" + ", ".join(n["removedPins"][:12]))
        lines.append(f"变化网络 {n['name']}: {' | '.join(bits)}")
    if not any(nets.get(k) for k in ("added", "removed", "changed")):
        lines.append("（无）")
    lines.append("== 器件差异 ==")
    for key, label in (("added", "新增器件"), ("removed", "移除器件")):
        for c in comps.get(key) or []:
            lines.append(f"{label}: {c['designator']} ({c.get('deviceName') or '?'})")
    for c in comps.get("changed") or []:
        parts = [f"{k}: {v['from']} → {v['to']}" for k, v in c.get("changes", {}).items()]
        lines.append(f"属性变化 {c['designator']}: {'; '.join(parts)}")
    if not any(comps.get(k) for k in ("added", "removed", "changed")):
        lines.append("（无）")
    pcb = diff.get("pcbDrc") or {}
    sch = diff.get("schematicDrc") or {}
    pb, pa = pcb.get("before") or {}, pcb.get("after") or {}
    sb, sa = sch.get("before") or {}, sch.get("after") or {}
    lines.append("== DRC ==")
    lines.append(f"PCB: {pb.get('state')}/{pb.get('totalCount')} → {pa.get('state')}/{pa.get('totalCount')} "
                 f"(新增 {len(pcb.get('newViolations') or [])}，修复 {len(pcb.get('fixedViolations') or [])})")
    lines.append(f"原理图: error {sb.get('errors', 0)} → {sa.get('errors', 0)}, warn {sb.get('warnings', 0)} → {sa.get('warnings', 0)} "
                 f"(新增 {len(sch.get('newViolations') or [])}，消失 {len(sch.get('fixedViolations') or [])})")
    cons = diff.get("consistency") or {}
    lines.append(f"PCB-原理图一致性: {'一致' if cons.get('before') else '不一致'} → {'一致' if cons.get('after') else '不一致'}")
    return "\n".join(lines) + "\n"
