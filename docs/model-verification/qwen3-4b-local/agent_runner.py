"""Minimal local agent loop for verifying Qwen3 (llama.cpp server) against the RevGuard Skill.

The model only gets one tool: run_command, which runs a restricted `python -m revguard ...`
command inside the repository with cwd=repo and returns stdout/stderr/exit_code.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

REPO = r"E:\DeepSeekHarnessData\workspace\revguard"
PY = r"C:\Program Files\Python312\python.exe"
SERVER = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
OUT = sys.argv[2] if len(sys.argv) > 2 else r"E:\DeepSeekHarnessData\workspace\qwen-run\artifacts"
MAX_TURNS = int(sys.argv[3]) if len(sys.argv) > 3 else 16
MODEL = sys.argv[4] if len(sys.argv) > 4 else "qwen3"

os.makedirs(OUT, exist_ok=True)

skill = open(os.path.join(REPO, "skills", "revguard", "SKILL.md"), "r", encoding="utf-8").read()

system_prompt = (
    "你是运行在本地 llama.cpp 上的 Qwen3-4B (Q4_K_M) 模型，正在作为 AI Agent 验证 RevGuard 改板守门员。\n"
    "你必须阅读并遵循下面这份 Agent Skill。你只有一个工具 run_command：它会在 RevGuard 仓库根目录执行一条命令，"
    "并返回 stdout、stderr 和 exit_code。\n"
    "规则：\n"
    "- 只允许调用形如 `python -m revguard <子命令> ...` 的命令（不要用 PowerShell 管道、重定向、分号或 &&；命令会被安全地逐参数执行）。\n"
    "- 不要修改仓库里已有的文件；输出文件请写到 E:\\DeepSeekHarnessData\\workspace\\qwen-run\\artifacts\\ 下。\n"
    "- 先思考，再调用 run_command；拿到工具结果后核对数字与退出码，不要凭空编造。\n"
    "- 完成全部样例后，用中文给出最终总结：version、doctor、三个样例的结论、退出码和关键数字，以及是否与预期一致。\n\n"
    "===== Agent Skill: revguard =====\n" + skill + "\n===== End Agent Skill =====\n"
)

user_prompt = (
    "请按 RevGuard Skill 的流程，使用 run_command 工具完成一次离线模型验证，并汇报结果：\n"
    "1) 运行 `python -m revguard version` 和 `python -m revguard doctor`。\n"
    "2) 样例一（坏料号，预期 FAIL、退出码 2）：基线 examples/demo/quick-baseline.json，"
    "候选 examples/demo/quick-bad-supplier.snapshot.json，合同 examples/demo/quickstart-minimal.json；"
    "预期共 117 项，通过 116、未通过 1，唯一未通过项为「保留料号 R1」（期望 C176465，实际 C9999999）。"
    "请运行 check，并把 --report 与 --json-out 写到 E:\\DeepSeekHarnessData\\workspace\\qwen-run\\artifacts\\bad-supplier.report.md 和 bad-supplier.check.json。\n"
    "3) 样例二（评审豁免候选，预期 PASS、退出码 0）：基线 examples/demo/quick-baseline.json，"
    "候选 examples/demo/quick-fixed.snapshot.json，合同 examples/demo/quickstart-import-accepted.json；"
    "预期共 119 项全部通过。请运行 check，并把 --report 与 --json-out 写到 E:\\DeepSeekHarnessData\\workspace\\qwen-run\\artifacts\\accepted.report.md 和 accepted.check.json。\n"
    "4) 样例三（diff）：基线 examples/demo/quick-baseline.json，候选 examples/demo/quick-fixed.snapshot.json，"
    "预期 PCB DRC failed/1 → failed/11（新增 9，修复 1）、原理图 warn 1 → 1（新增 0，消失 0）、一致性 不一致 → 一致。请运行 diff 核对。\n"
    "全部核对完成后给出最终总结。"
)

messages = [
    {"role": "system", "content": system_prompt},
    {"role": "user", "content": user_prompt},
]

tools = [{
    "type": "function",
    "function": {
        "name": "run_command",
        "description": "Run a restricted RevGuard CLI command in the repository root and return stdout, stderr, exit_code.",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string", "description": "A command like: python -m revguard check --baseline ... --candidate ... --contract ..."}},
            "required": ["command"],
        },
    },
}]

ALLOWED = re.compile(r"^python(?:\.exe)?(?:\s+-X\s+utf8)?\s+-m\s+revguard\s+(version|doctor|check|diff|snapshot|init-contract)(\s|$)")


def run_command(command: str) -> dict:
    command = command.strip()
    if not ALLOWED.match(command):
        return {"stdout": "", "stderr": "工具只允许执行 `python -m revguard ...` 命令", "exit_code": 126}
    parts = command.split()
    if parts[0].lower() in ("python", "python.exe"):
        parts = parts[1:]
    else:
        parts = parts[1:]
    if parts[:2] == ["-X", "utf8"]:
        parts = parts[2:]
    # parts starts with "-m revguard ..." (we removed the leading "python"),
    # so do not add a second "-m" here.
    argv = [PY, "-X", "utf8"] + parts
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        p = subprocess.run(argv, cwd=REPO, env=env, capture_output=True, timeout=90)
        stdout = p.stdout.decode("utf-8", errors="replace")
        stderr = p.stderr.decode("utf-8", errors="replace")
        return {"stdout": stdout, "stderr": stderr, "exit_code": p.returncode}
    except subprocess.TimeoutExpired:
        return {"stdout": "", "stderr": "timeout", "exit_code": 124}


def chat(payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(SERVER.rstrip("/") + "/v1/chat/completions", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read().decode("utf-8"))


transcript_lines = []
json_log = []


def log(line: str):
    print(line, flush=True)
    transcript_lines.append(line)


log(f"# Qwen local verification transcript — started {datetime.now().isoformat(timespec='seconds')}")
log(f"# server={SERVER} repo={REPO} skill_chars={len(skill)}")
tool_count = 0
t_start = time.time()

final_content = ""
for turn in range(1, MAX_TURNS + 1):
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 900,
        "tools": tools,
        "tool_choice": "auto",
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        resp = chat(payload)
    except Exception as e:  # noqa: BLE001
        log(f"[turn {turn}] HTTP error: {e}")
        break
    choice = resp["choices"][0]
    msg = choice["message"]
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or ""
    tool_calls = msg.get("tool_calls") or []
    messages.append({"role": "assistant", **({"content": content} if content else {}),
                     **({"tool_calls": tool_calls} if tool_calls else {})})
    log(f"\n===== turn {turn} (finish_reason={choice.get('finish_reason')}) =====")
    if reasoning:
        log(f"[reasoning] {reasoning[:2000]}")
    if content:
        log(f"[assistant] {content}")
    json_log.append({"turn": turn, "content": content, "reasoning": reasoning[:4000], "tool_calls": tool_calls})
    if tool_calls:
        for tc in tool_calls:
            fn = tc["function"]
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:
                args = {"command": fn.get("arguments", "")}
            command = args.get("command", "")
            result = run_command(command)
            tool_count += 1
            log(f"[tool:{fn.get('name')}] {command}")
            log(f"[exit={result['exit_code']}]")
            if result["stdout"]:
                log("--- stdout ---\n" + result["stdout"].rstrip())
            if result["stderr"]:
                log("--- stderr ---\n" + result["stderr"].rstrip())
            messages.append({"role": "tool", "tool_call_id": tc.get("id", f"call_{tool_count}"),
                             "content": json.dumps(result, ensure_ascii=False)})
        continue
    final_content = content
    break

elapsed = time.time() - t_start
log(f"\n# finished: turns, tool_calls={tool_count}, elapsed={elapsed:.1f}s")
with open(os.path.join(OUT, "qwen-run-transcript.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(transcript_lines) + "\n")
with open(os.path.join(OUT, "qwen-run-log.json"), "w", encoding="utf-8") as f:
    json.dump({"server": SERVER, "tool_calls": tool_count, "elapsed": elapsed, "turns": json_log,
               "final": final_content}, f, ensure_ascii=False, indent=2)
print("DONE", flush=True)
