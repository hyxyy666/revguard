"""RevGuard MCP server (stdio, JSON-RPC 2.0, stdlib only).

Exposes the RevGuard workflow to any MCP-capable AI Agent:

    revguard_doctor         -> check lceda-pro CLI / open sessions
    revguard_snapshot       -> extract a baseline / candidate snapshot
    revguard_init_contract  -> build a change contract from a baseline snapshot
    revguard_check          -> verify a candidate against the contract (PASS/FAIL)
    revguard_diff           -> inspect net/component/DRC differences

Transport: one JSON object per line on stdin/stdout (MCP stdio), with
Content-Length framing accepted on input for robustness.  The server never
prints anything else to stdout, so the JSON-RPC stream stays clean.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import __version__
from .contract import make_contract, validate_contract
from .gate import diff_snapshots, evaluate
from .lceda import LcedaError, doctor as lceda_doctor
from .report import render_diff_text, render_report
from .snapshot import load_json, save_json, snapshot_brief, take_snapshot

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
LATEST_PROTOCOL = "2025-06-18"

_JSON_STR = {"type": "string"}
_OUT_PATH = {"type": "string", "description": "Output file path (relative paths resolve from the server cwd)."}


def _tool(name, title, description, properties, required=None):
    return {
        "name": name,
        "title": title,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": list(required or []),
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool(
        "revguard_doctor",
        "检查嘉立创EDA CLI",
        "检查本机 lceda-pro CLI 是否可用（版本、路径、已打开的编辑器会话）。",
        {},
    ),
    _tool(
        "revguard_snapshot",
        "生成工程快照",
        "用嘉立创EDA专业版以无界面方式打开【工程副本】，抽取原理图网表/PCB 器件焊盘网络/原理图与 PCB DRC/一致性，"
        "归一化成快照 JSON。原工程不会被修改。耗时约 30-120 秒，请为工具调用设置足够超时。返回快照摘要与输出路径。",
        {
            "project": {"type": "string", "description": ".eprj2 / .eprj3 工程文件路径（或工程目录）"},
            "out": {"type": "string", "description": "快照 JSON 输出路径；省略时写到工程旁的 <工程名>.snapshot.json"},
            "rawOut": {"type": "string", "description": "可选：同时保存原始编辑器提取数据"},
            "sessionId": {"type": "string", "description": "可选：复用已打开的 lceda-pro 会话（不复制工程）"},
            "timeout": {"type": "integer", "minimum": 10, "maximum": 1800, "description": "编辑器 JS 执行超时秒数，默认 240"},
        },
        ["project"],
    ),
    _tool(
        "revguard_init_contract",
        "生成改板合同",
        "从基线快照生成改板合同 JSON：默认锁定所有原理图网络/器件/封装/BOM 料号不变，不允许新增 PCB DRC 违规和原理图 DRC error。"
        "可用 allowChangeNets / allowChangeRefs 放行指定改动，或调整 gates 阈值。",
        {
            "snapshotPath": {"type": "string", "description": "基线快照 JSON 路径"},
            "out": {"type": "string", "description": "合同 JSON 输出路径；省略时写到快照旁的 <快照名>.contract.json"},
            "title": _JSON_STR,
            "id": _JSON_STR,
            "description": _JSON_STR,
            "allowChangeNets": {"type": "array", "items": _JSON_STR, "description": "允许变化的网络名"},
            "allowChangeRefs": {"type": "array", "items": _JSON_STR, "description": "允许变化的器件位号"},
            "enablePcbMatch": {"type": "boolean", "description": "是否要求 PCB 与原理图网表一致；默认跟随基线一致性"},
            "gates": {
                "type": "object",
                "description": "门禁覆盖：maxNewPcbViolations / maxPcbDrcViolations / maxNewSchematicErrors / maxNewSchematicWarnings / allowedPcbRules / allowedSchematicRules / pcbSchematicNetlistMatch",
                "additionalProperties": True,
            },
        },
        ["snapshotPath"],
    ),
    _tool(
        "revguard_check",
        "改板守门检查",
        "用合同对比基线与候选快照，返回 PASS/FAIL、逐项检查、差异与 Markdown 报告。"
        "结论为 FAIL 仍是正常判定（isError 为 false）；只有输入/环境错误才是 isError。",
        {
            "baseline": {"type": "string", "description": "基线快照 JSON 路径"},
            "candidate": {"type": "string", "description": "候选快照 JSON 路径"},
            "contract": {"type": "string", "description": "合同 JSON 路径；省略时用默认门禁（网表一致 + 不新增 PCB 违规 + 不新增原理图 error）"},
            "report": {"type": "string", "description": "可选：Markdown 报告输出路径"},
            "jsonOut": {"type": "string", "description": "可选：判定结果 JSON 输出路径"},
        },
        ["baseline", "candidate"],
    ),
    _tool(
        "revguard_diff",
        "快照差异",
        "对比两个快照的网络、器件、PCB/原理图 DRC 与一致性差异（不做门禁判定）。",
        {
            "baseline": {"type": "string", "description": "基线快照 JSON 路径"},
            "candidate": {"type": "string", "description": "候选快照 JSON 路径"},
            "jsonOut": {"type": "string", "description": "可选：差异 JSON 输出路径"},
        },
        ["baseline", "candidate"],
    ),
]


# ------------------------------------------------------------------ helpers

def _text(obj):
    if isinstance(obj, str):
        return obj
    return json.dumps(obj, ensure_ascii=False, indent=1)


def _ok(payload):
    return {"content": [{"type": "text", "text": _text(payload)}], "isError": False}


def _err(message):
    return {"content": [{"type": "text", "text": f"revguard 错误: {message}"}], "isError": True}


def _default_snapshot_out(project):
    p = Path(project)
    if p.is_dir() or not p.suffix:
        return p / "revguard.snapshot.json"
    return p.with_name(p.stem + ".snapshot.json")


def _default_contract_out(snapshot_path):
    p = Path(snapshot_path)
    return p.with_name(p.stem + ".contract.json")


ALLOWED_GATE_KEYS = (
    "pcbSchematicNetlistMatch",
    "maxPcbDrcViolations",
    "maxNewPcbViolations",
    "maxNewSchematicErrors",
    "maxNewSchematicWarnings",
    "allowedPcbRules",
    "allowedSchematicRules",
)


def _call_doctor(args, exe=None):
    return _ok(lceda_doctor(exe=exe))


def _call_snapshot(args, exe=None):
    project = args["project"]
    out = args.get("out") or str(_default_snapshot_out(project))
    timeout = int(args.get("timeout") or 240)
    snap, raw, info = take_snapshot(
        project,
        exe=exe,
        session_id=args.get("sessionId"),
        timeout=timeout,
    )
    save_json(snap, out)
    if args.get("rawOut"):
        save_json(raw, args["rawOut"])
    brief = snapshot_brief(snap)
    brief["out"] = str(Path(out).resolve())
    if args.get("rawOut"):
        brief["rawOut"] = str(Path(args["rawOut"]).resolve())
    brief["sessionId"] = info.get("sessionId")
    return _ok(brief)


def _call_init_contract(args):
    snap = load_json(args["snapshotPath"])
    gates = {}
    for key in ALLOWED_GATE_KEYS:
        if key in (args.get("gates") or {}):
            gates[key] = args["gates"][key]
    enable = args.get("enablePcbMatch")
    contract = make_contract(
        snap,
        title=args.get("title", ""),
        contract_id=args.get("id"),
        description=args.get("description", ""),
        allow_change_nets=args.get("allowChangeNets") or [],
        allow_change_refs=args.get("allowChangeRefs") or [],
        enable_pcb_match=enable,
        gates=gates or None,
    )
    validate_contract(contract)
    out = args.get("out") or str(_default_contract_out(args["snapshotPath"]))
    save_json(contract, out)
    return _ok({
        "contractPath": str(Path(out).resolve()),
        "contract": contract,
        "summary": {
            "preservedNets": len(contract["preserve"]["nets"]),
            "preservedComponents": len(contract["preserve"]["components"]),
            "gates": contract["gates"],
        },
    })


def _call_check(args):
    baseline = load_json(args["baseline"])
    candidate = load_json(args["candidate"])
    if args.get("contract"):
        contract = validate_contract(load_json(args["contract"]))
    else:
        contract = validate_contract({
            "schema": "revguard.contract/1",
            "id": "default",
            "title": "默认门禁：PCB/原理图网表一致 + 不新增 DRC",
            "gates": {"pcbSchematicNetlistMatch": True, "maxNewPcbViolations": 0, "maxNewSchematicErrors": 0},
        })
    result = evaluate(contract, baseline, candidate)
    report_text = render_report(result, contract)
    if args.get("jsonOut"):
        save_json(result, args["jsonOut"])
    if args.get("report"):
        rp = Path(args["report"])
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(report_text, encoding="utf-8")
    failed = [c for c in result.get("checks") or [] if c.get("status") != "PASS"]
    meta = {
        "verdict": result.get("verdict"),
        "passed": result["summary"].get("passed"),
        "failed": result["summary"].get("failed"),
        "total": result["summary"].get("total"),
        "contractId": contract.get("id"),
        "failedChecks": failed[:50],
        "reportPath": str(Path(args["report"]).resolve()) if args.get("report") else None,
        "jsonOut": str(Path(args["jsonOut"]).resolve()) if args.get("jsonOut") else None,
    }
    return _ok({"result": meta, "reportMarkdown": report_text})


def _call_diff(args):
    baseline = load_json(args["baseline"])
    candidate = load_json(args["candidate"])
    diff = diff_snapshots(baseline, candidate)
    if args.get("jsonOut"):
        save_json(diff, args["jsonOut"])
    return _ok({"diff": diff, "text": render_diff_text(diff)})


def call_tool(name, args, *, exe=None):
    """Dispatch a tool call.  Raises KeyError for unknown tool, others on failure."""
    args = args or {}
    if name == "revguard_doctor":
        return _call_doctor(args, exe=exe)
    if name == "revguard_snapshot":
        return _call_snapshot(args, exe=exe)
    if name == "revguard_init_contract":
        return _call_init_contract(args)
    if name == "revguard_check":
        return _call_check(args)
    if name == "revguard_diff":
        return _call_diff(args)
    raise KeyError(name)


# -------------------------------------------------------------- JSON-RPC loop

def _result(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _handle(message, exe=None):
    """Handle one JSON-RPC message; return a response dict or None for notifications."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, -32600, "Invalid Request")
    method = message.get("method")
    mid = message.get("id")
    is_notification = "id" not in message
    params = message.get("params") or {}

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in PROTOCOL_VERSIONS else LATEST_PROTOCOL
        return _result(mid, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "revguard", "title": "RevGuard 改板守门员", "version": __version__},
            "instructions": (
                "RevGuard 校验嘉立创EDA改板是否守住约束。标准流程："
                "1) revguard_snapshot 对改板前工程生成基线快照；"
                "2) revguard_init_contract 用基线快照生成改板合同（可放行指定网络/器件）；"
                "3) 让 EDA 改动工程并保存；"
                "4) revguard_snapshot 对改板后工程生成候选快照；"
                "5) revguard_check 对比基线与候选，FAIL 时按报告定位违规改动并回滚。"
            ),
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if is_notification:
        return None
    if method == "ping":
        return _result(mid, {})
    if method == "tools/list":
        return _result(mid, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        spec = next((t for t in TOOLS if t["name"] == name), None)
        if spec is None:
            return _error(mid, -32602, f"未知工具: {name}")
        if not isinstance(args, dict):
            return _error(mid, -32602, "arguments 必须是对象")
        missing = [k for k in spec["inputSchema"].get("required", []) if k not in args]
        if missing:
            return _error(mid, -32602, f"缺少必填参数: {', '.join(missing)}")
        try:
            out = call_tool(name, args, exe=exe)
            return _result(mid, out)
        except (LcedaError, FileNotFoundError, ValueError, KeyError, TypeError) as exc:
            return _result(mid, _err(str(exc)))
        except Exception as exc:  # keep the server alive on unexpected failures
            return _result(mid, _err(f"{type(exc).__name__}: {exc}"))
    return _error(mid, -32601, f"Method not found: {method}")


def _write(stream, obj):
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    stream.write(data + b"\n")
    stream.flush()


def serve(exe=None, stdin=None, stdout=None):
    """Run the MCP stdio loop.  ``stdin``/``stdout`` accept binary streams (tests)."""
    in_stream = stdin if stdin is not None else sys.stdin.buffer
    out_stream = stdout if stdout is not None else sys.stdout.buffer
    while True:
        line = in_stream.readline()
        if not line:
            break
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                _write(out_stream, _error(None, -32700, "Parse error"))
                continue
            while True:
                hdr = in_stream.readline()
                if not hdr or hdr.strip() == b"":
                    break
            payload = in_stream.read(length)
            try:
                message = json.loads(payload.decode("utf-8"))
            except ValueError:
                _write(out_stream, _error(None, -32700, "Parse error"))
                continue
        else:
            try:
                message = json.loads(stripped.decode("utf-8"))
            except ValueError:
                _write(out_stream, _error(None, -32700, "Parse error"))
                continue
        response = _handle(message, exe=exe)
        if response is not None:
            _write(out_stream, response)


if __name__ == "__main__":
    serve()
