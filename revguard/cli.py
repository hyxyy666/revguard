"""RevGuard CLI entry point: `python -m revguard <command>`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .contract import load_contract, make_contract, validate_contract
from .gate import diff_snapshots, evaluate
from .lceda import LcedaError, doctor as lceda_doctor
from .report import render_diff_text, render_report
from .snapshot import load_json, save_json, snapshot_brief, take_snapshot


def _fix_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=1))


def _split_list(text):
    if not text:
        return []
    return [p.strip() for p in text.replace("，", ",").split(",") if p.strip()]


def cmd_doctor(args):
    out = lceda_doctor(exe=args.exe)
    _print_json(out)
    return 0 if out.get("ok") else 1


def cmd_snapshot(args):
    snap, raw, info = take_snapshot(
        args.project,
        exe=args.exe,
        session_id=args.session,
        timeout=args.timeout,
    )
    out_path = Path(args.out)
    save_json(snap, out_path)
    if args.raw_out:
        save_json(raw, args.raw_out)
    brief = snapshot_brief(snap)
    brief["out"] = str(out_path.resolve())
    if not args.quiet:
        _print_json(brief)
    return 0


def cmd_init_contract(args):
    snap = load_json(args.snapshot)
    gates = {}
    if args.max_new_pcb_violations is not None:
        gates["maxNewPcbViolations"] = args.max_new_pcb_violations
    if args.max_pcb_drc_violations is not None:
        gates["maxPcbDrcViolations"] = args.max_pcb_drc_violations
    if args.max_new_schematic_errors is not None:
        gates["maxNewSchematicErrors"] = args.max_new_schematic_errors
    enable = None
    if args.enable_pcb_match:
        enable = True
    elif args.disable_pcb_match:
        enable = False
    contract = make_contract(
        snap,
        title=args.title,
        contract_id=args.id,
        description=args.description,
        allow_change_nets=_split_list(args.allow_change_nets),
        allow_change_refs=_split_list(args.allow_change_refs),
        enable_pcb_match=enable,
        gates=gates or None,
    )
    validate_contract(contract)
    out_path = Path(args.out)
    save_json(contract, out_path)
    print(f"已生成合同: {out_path.resolve()}")
    print(f"  保留网络 {len(contract['preserve']['nets'])} 个；保留器件 {len(contract['preserve']['components'])} 个；"
          f"门禁: {json.dumps(contract['gates'], ensure_ascii=False)}")
    return 0


def cmd_check(args):
    baseline = load_json(args.baseline)
    candidate = load_json(args.candidate)
    if args.contract:
        contract = load_contract(args.contract)
    else:
        contract = validate_contract({
            "schema": "revguard.contract/1",
            "id": "default",
            "title": "默认门禁：PCB/原理图网表一致 + 不新增 DRC",
            "gates": {"pcbSchematicNetlistMatch": True, "maxNewPcbViolations": 0, "maxNewSchematicErrors": 0},
        })
    result = evaluate(contract, baseline, candidate)
    if args.json_out:
        save_json(result, args.json_out)
    report_text = render_report(result, contract)
    if args.report:
        p = Path(args.report)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(report_text, encoding="utf-8")
    if args.quiet:
        print(f"{result['verdict']} (passed {result['summary']['passed']}/{result['summary']['total']})")
    else:
        print(report_text)
    return 0 if result["verdict"] == "PASS" else 2


def cmd_diff(args):
    baseline = load_json(args.baseline)
    candidate = load_json(args.candidate)
    diff = diff_snapshots(baseline, candidate)
    if args.json_out:
        save_json(diff, args.json_out)
    if not args.quiet:
        print(render_diff_text(diff))
    return 0


def cmd_mcp(args):
    from .mcp import serve

    serve(exe=args.exe)
    return 0


def cmd_version(args):
    print(f"revguard {__version__}")
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="revguard", description="RevGuard 改板守门员 — AI 改板的验证与回滚门禁（嘉立创EDA 专业版）")
    p.add_argument("--version", action="version", version=f"revguard {__version__}")
    p.add_argument("--exe", default=None, help="lceda-pro.exe 路径（默认自动发现 / LCEDA_PRO_EXE）")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("doctor", help="检查 lceda-pro CLI 与会话")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("snapshot", help="对工程副本做基线/候选快照（不修改原工程）")
    sp.add_argument("project", help=".eprj2 / .eprj3 工程路径")
    sp.add_argument("-o", "--out", default="snapshot.json")
    sp.add_argument("--raw-out", default=None, help="同时保存原始编辑器提取数据")
    sp.add_argument("--session", default=None, help="复用已打开的 lceda-pro 会话（不复制工程）")
    sp.add_argument("--timeout", type=int, default=240)
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_snapshot)

    sp = sub.add_parser("init-contract", help="从基线快照生成最小改板合同")
    sp.add_argument("--snapshot", required=True)
    sp.add_argument("-o", "--out", default="contract.json")
    sp.add_argument("--title", default="")
    sp.add_argument("--id", default=None)
    sp.add_argument("--description", default="")
    sp.add_argument("--allow-change-nets", default="", help="允许变化的网络名，逗号分隔")
    sp.add_argument("--allow-change-refs", default="", help="允许变化的器件位号，逗号分隔")
    sp.add_argument("--enable-pcb-match", action="store_true")
    sp.add_argument("--disable-pcb-match", action="store_true")
    sp.add_argument("--max-new-pcb-violations", type=int, default=None)
    sp.add_argument("--max-pcb-drc-violations", type=int, default=None)
    sp.add_argument("--max-new-schematic-errors", type=int, default=None)
    sp.set_defaults(func=cmd_init_contract)

    sp = sub.add_parser("check", help="用合同对比基线与候选快照，输出 PASS/FAIL 与报告")
    sp.add_argument("--baseline", required=True)
    sp.add_argument("--candidate", required=True)
    sp.add_argument("--contract", default=None)
    sp.add_argument("--report", default=None, help="Markdown 报告输出路径")
    sp.add_argument("--json-out", default=None, help="JSON 判定结果输出路径")
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_check)

    sp = sub.add_parser("diff", help="查看两个快照的网表/器件/DRC 差异")
    sp.add_argument("--baseline", required=True)
    sp.add_argument("--candidate", required=True)
    sp.add_argument("--json-out", default=None)
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_diff)

    sp = sub.add_parser("mcp", help="以 MCP stdio server 运行（供 AI Agent 调用）")
    sp.set_defaults(func=cmd_mcp)

    sp = sub.add_parser("version", help="显示版本")
    sp.set_defaults(func=cmd_version)
    return p


def main(argv=None):
    _fix_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except LcedaError as exc:
        print(f"[revguard] lceda-pro 错误: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"[revguard] 文件不存在: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"[revguard] 输入错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
