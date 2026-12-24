"""Tests for the MCP stdio server (framing, handshake, tools, error paths)."""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.helpers import DEMO, demo, load

from revguard.mcp import TOOLS, _default_contract_out, _default_snapshot_out, call_tool, serve


def run_mcp(messages, exe=None):
    """Feed JSON-RPC messages as line-delimited JSON; return parsed response list."""
    payload = "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in messages).encode("utf-8")
    out = io.BytesIO()
    serve(exe=exe, stdin=io.BytesIO(payload), stdout=out)
    return [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines() if line.strip()]


def rpc(mid, method, params=None):
    msg = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


class HandshakeTests(unittest.TestCase):
    def test_initialize_echoes_supported_protocol(self):
        responses = run_mcp([
            rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "t", "version": "1"}}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        ])
        self.assertEqual(len(responses), 1)  # notification produces no response
        res = responses[0]["result"]
        self.assertEqual(res["protocolVersion"], "2025-06-18")
        self.assertEqual(res["serverInfo"]["name"], "revguard")
        self.assertEqual(res["capabilities"], {"tools": {"listChanged": False}})
        self.assertIn("revguard_snapshot", res["instructions"])

    def test_initialize_falls_back_to_latest_for_unknown_version(self):
        responses = run_mcp([rpc(1, "initialize", {"protocolVersion": "1999-01-01"})])
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-06-18")

    def test_ping_and_unknown_method(self):
        responses = run_mcp([rpc(1, "ping"), rpc(2, "nope/method")])
        self.assertEqual(responses[0]["result"], {})
        self.assertEqual(responses[1]["error"]["code"], -32601)

    def test_missing_protocol_version_falls_back(self):
        responses = run_mcp([rpc(1, "initialize", {})])
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-06-18")

    def test_invalid_json_line_returns_parse_error(self):
        out = io.BytesIO()
        serve(stdin=io.BytesIO(b"{not json}\n"), stdout=out)
        resp = json.loads(out.getvalue().decode("utf-8").strip())
        self.assertEqual(resp["error"]["code"], -32700)

    def test_content_length_framing_accepted(self):
        body = json.dumps(rpc(7, "ping")).encode("utf-8")
        framed = b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
        out = io.BytesIO()
        serve(stdin=io.BytesIO(framed), stdout=out)
        resp = json.loads(out.getvalue().decode("utf-8").strip())
        self.assertEqual(resp["id"], 7)
        self.assertEqual(resp["result"], {})


class ToolListTests(unittest.TestCase):
    def test_tools_list(self):
        responses = run_mcp([rpc(1, "tools/list")])
        tools = responses[0]["result"]["tools"]
        names = [t["name"] for t in tools]
        self.assertEqual(names, [
            "revguard_doctor", "revguard_snapshot", "revguard_init_contract",
            "revguard_check", "revguard_diff",
        ])
        for t in tools:
            self.assertIn("inputSchema", t)
            self.assertEqual(t["inputSchema"]["type"], "object")

    def test_schema_required_fields(self):
        by_name = {t["name"]: t for t in TOOLS}
        self.assertEqual(by_name["revguard_snapshot"]["inputSchema"]["required"], ["project"])
        self.assertEqual(by_name["revguard_init_contract"]["inputSchema"]["required"], ["snapshotPath"])
        self.assertEqual(by_name["revguard_check"]["inputSchema"]["required"], ["baseline", "candidate"])
        self.assertEqual(by_name["revguard_diff"]["inputSchema"]["required"], ["baseline", "candidate"])
        self.assertEqual(by_name["revguard_doctor"]["inputSchema"]["required"], [])


class ToolCallTests(unittest.TestCase):
    def test_check_strict_fails(self):
        responses = run_mcp([rpc(3, "tools/call", {"name": "revguard_check", "arguments": {
            "baseline": str(demo("quick-baseline.json")),
            "candidate": str(demo("quick-fixed.snapshot.json")),
            "contract": str(demo("quickstart-import-strict.json")),
        }})])
        result = responses[0]["result"]
        self.assertFalse(result["isError"])
        payload = json.loads(result["content"][0]["text"])
        self.assertEqual(payload["result"]["verdict"], "FAIL")
        self.assertEqual(payload["result"]["failed"], 2)
        self.assertEqual([c["id"] for c in payload["result"]["failedChecks"]],
                         ["gate.maxNewPcbViolations", "gate.maxPcbDrcViolations"])
        self.assertIn("# RevGuard 改板验证报告", payload["reportMarkdown"])

    def test_check_accepted_passes(self):
        responses = run_mcp([rpc(3, "tools/call", {"name": "revguard_check", "arguments": {
            "baseline": str(demo("quick-baseline.json")),
            "candidate": str(demo("quick-fixed.snapshot.json")),
            "contract": str(demo("quickstart-import-accepted.json")),
        }})])
        payload = json.loads(responses[0]["result"]["content"][0]["text"])
        self.assertEqual(payload["result"]["verdict"], "PASS")
        self.assertEqual(payload["result"]["passed"], 119)

    def test_check_default_contract_when_missing(self):
        responses = run_mcp([rpc(3, "tools/call", {"name": "revguard_check", "arguments": {
            "baseline": str(demo("quick-baseline.json")),
            "candidate": str(demo("quick-baseline.json")),
        }})])
        payload = json.loads(responses[0]["result"]["content"][0]["text"])
        self.assertEqual(payload["result"]["verdict"], "FAIL")  # default demand PCB match
        self.assertEqual(payload["result"]["contractId"], "default")

    def test_diff_tool(self):
        responses = run_mcp([rpc(3, "tools/call", {"name": "revguard_diff", "arguments": {
            "baseline": str(demo("quick-baseline.json")),
            "candidate": str(demo("quick-fixed.snapshot.json")),
        }})])
        payload = json.loads(responses[0]["result"]["content"][0]["text"])
        self.assertEqual(payload["diff"]["pcbDrc"]["after"]["totalCount"], 11)
        self.assertIn("PCB: failed/1 → failed/11", payload["text"])

    def test_unknown_tool(self):
        responses = run_mcp([rpc(4, "tools/call", {"name": "nope", "arguments": {}})])
        self.assertIn("error", responses[0])
        self.assertEqual(responses[0]["error"]["code"], -32602)

    def test_missing_required_argument_is_protocol_error(self):
        responses = run_mcp([rpc(6, "tools/call", {"name": "revguard_check", "arguments": {}})])
        self.assertIn("error", responses[0])
        self.assertEqual(responses[0]["error"]["code"], -32602)
        self.assertIn("缺少必填参数", responses[0]["error"]["message"])
        self.assertIn("baseline", responses[0]["error"]["message"])

    def test_doctor_tool_forwards_exe(self):
        from unittest import mock

        with mock.patch("revguard.mcp.lceda_doctor", return_value={"ok": True, "sessions": []}) as fake:
            responses = run_mcp(
                [rpc(7, "tools/call", {"name": "revguard_doctor", "arguments": {}})],
                exe="X:/lceda-pro.exe",
            )
            fake.assert_called_once_with(exe="X:/lceda-pro.exe")
        payload = json.loads(responses[0]["result"]["content"][0]["text"])
        self.assertTrue(payload["ok"])

    def test_missing_file_is_tool_error(self):
        responses = run_mcp([rpc(5, "tools/call", {"name": "revguard_check", "arguments": {
            "baseline": "does-not-exist.json", "candidate": "does-not-exist.json",
        }})])
        result = responses[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("revguard 错误", result["content"][0]["text"])

    def test_check_writes_report_and_json(self):
        with tempfile.TemporaryDirectory() as td:
            report = Path(td) / "r.md"
            js = Path(td) / "r.json"
            responses = run_mcp([rpc(1, "tools/call", {"name": "revguard_check", "arguments": {
                "baseline": str(demo("quick-baseline.json")),
                "candidate": str(demo("quick-bad-supplier.snapshot.json")),
                "contract": str(demo("quickstart-minimal.json")),
                "report": str(report),
                "jsonOut": str(js),
            }})])
            payload = json.loads(responses[0]["result"]["content"][0]["text"])
            self.assertEqual(payload["result"]["reportPath"], str(report.resolve()))
            self.assertTrue(report.is_file())
            self.assertIn("保留料号 R1", report.read_text(encoding="utf-8"))
            self.assertEqual(load(js)["verdict"], "FAIL")

    def test_init_contract_tool(self):
        with tempfile.TemporaryDirectory() as td:
            snap = Path(td) / "base.snapshot.json"
            shutil.copy2(DEMO / "quick-baseline.json", snap)
            out = Path(td) / "new.contract.json"
            args = {"snapshotPath": str(snap), "out": str(out), "title": "T",
                    "allowChangeNets": ["VCC"], "gates": {"maxPcbDrcViolations": 11,
                                                           "allowedPcbRules": ["safeClearance"],
                                                           "pcbSchematicNetlistMatch": True}}
            responses = run_mcp([rpc(1, "tools/call", {"name": "revguard_init_contract", "arguments": args})])
            payload = json.loads(responses[0]["result"]["content"][0]["text"])
            self.assertEqual(payload["contractPath"], str(out.resolve()))
            contract = load(out)
            self.assertEqual(contract["title"], "T")
            self.assertNotIn("VCC", contract["preserve"]["nets"])
            self.assertEqual(contract["gates"]["maxPcbDrcViolations"], 11)
            self.assertEqual(contract["gates"]["allowedPcbRules"], ["safeClearance"])
            self.assertTrue(contract["gates"]["pcbSchematicNetlistMatch"])

    def test_init_contract_ignores_unknown_gate_keys(self):
        with tempfile.TemporaryDirectory() as td:
            snap = Path(td) / "b.json"
            shutil.copy2(DEMO / "quick-baseline.json", snap)
            out = Path(td) / "c.json"
            rpc_msg = rpc(1, "tools/call", {"name": "revguard_init_contract", "arguments": {
                "snapshotPath": str(snap), "out": str(out),
                "gates": {"maxPcbDrcViolations": 2, "evilKey": 1},
            }})
            run_mcp([rpc_msg])
            self.assertNotIn("evilKey", load(out)["gates"])
            self.assertEqual(load(out)["gates"]["maxPcbDrcViolations"], 2)


class DefaultPathTests(unittest.TestCase):
    def test_default_snapshot_out(self):
        self.assertEqual(_default_snapshot_out("C:/x/quickstart.eprj2").name, "quickstart.snapshot.json")
        self.assertEqual(_default_snapshot_out("C:/x/projdir").name, "revguard.snapshot.json")

    def test_default_contract_out(self):
        self.assertEqual(_default_contract_out("C:/x/base.snapshot.json").name, "base.snapshot.contract.json")

    def test_call_tool_direct_doctor_unknown(self):
        with self.assertRaises(KeyError):
            call_tool("revguard_unknown", {})


if __name__ == "__main__":
    unittest.main()
