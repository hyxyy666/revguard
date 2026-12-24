"""Thin, dependency-free wrapper around the 嘉立创EDA 专业版 (lceda-pro) CLI.

Only uses the Python standard library so the toolkit runs on a fresh Windows
machine with nothing but Python + the EDA installed.

CLI facts (lceda-pro 4.1.x):
  * ``lceda-pro open --path <project> [--headless true]`` prints a JSON
    envelope ``{ok, value:{sessionId, path, ...}}``.
  * ``lceda-pro invoke --session <id> --code-file <js> --timeout <ms>`` runs
    the JS body inside the editor and prints ``{ok, value, logs, durationMs}``.
  * ``lceda-pro session close --session <id> --destroy`` closes a session
    (never call ``lceda-pro stop``: it stops the shared server).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

EXE_ENV = "LCEDA_PRO_EXE"
_CANDIDATES = [
    r"D:\lceda-pro\lceda-pro.exe",
    r"C:\Program Files\LCEDA Pro\lceda-pro.exe",
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"C:\lceda-pro\lceda-pro.exe",
]


class LcedaError(RuntimeError):
    """Raised when the lceda-pro CLI cannot be found or reports a failure."""

    def __init__(self, message, payload=None, command=None):
        super().__init__(message)
        self.payload = payload
        self.command = command


def find_cli(explicit=None):
    """Locate the lceda-pro executable (explicit path > env var > defaults > PATH)."""
    candidates = []
    if explicit:
        candidates.append(str(explicit))
    if os.environ.get(EXE_ENV):
        candidates.append(os.environ[EXE_ENV])
    candidates.extend(_CANDIDATES)
    which = shutil.which("lceda-pro")
    if which:
        candidates.append(which)
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(Path(cand))
    raise LcedaError(
        "lceda-pro CLI 未找到。请安装嘉立创EDA专业版 4.1.x，或设置环境变量 "
        f"{EXE_ENV}=<lceda-pro.exe 的完整路径>。"
    )


def _parse_envelope(text):
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        return None
    start = min(starts)
    for end in range(len(text), start, -1):
        if text[end - 1] not in "}]":
            continue
        try:
            return json.loads(text[start:end])
        except ValueError:
            continue
    return None


def run_cli(args, exe=None, timeout=300):
    """Run ``lceda-pro <args>`` and return the parsed JSON envelope value."""
    exe = find_cli(exe)
    try:
        proc = subprocess.run(
            [exe] + [str(a) for a in args],
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise LcedaError(
            f"lceda-pro {' '.join(str(a) for a in args[:2])} 超时（{timeout}s）",
            command=args,
        ) from exc
    except OSError as exc:
        raise LcedaError(f"无法启动 lceda-pro: {exc}", command=args) from exc
    stdout = proc.stdout.decode("utf-8", "replace")
    stderr = proc.stderr.decode("utf-8", "replace")
    envelope = _parse_envelope(stdout) or _parse_envelope(stderr)
    if envelope is None:
        detail = (stderr or stdout).strip()[:800]
        raise LcedaError(
            f"lceda-pro {' '.join(str(a) for a in args[:2])} 返回了无法解析的输出"
            f"（exit={proc.returncode}）: {detail}",
            command=args,
        )
    if isinstance(envelope, dict) and envelope.get("ok") is False:
        err = envelope.get("error") or envelope
        raise LcedaError(
            f"lceda-pro {' '.join(str(a) for a in args[:2])} 失败: "
            + json.dumps(err, ensure_ascii=False)[:800],
            payload=envelope,
            command=args,
        )
    return envelope


def doctor(exe=None, timeout=30):
    """Collect environment facts for `revguard doctor`."""
    exe = find_cli(exe)
    out = {"cli": exe, "version": "", "sessions": [], "ok": False}
    try:
        help_env = run_cli(["--help"], exe=exe, timeout=timeout)
        # --help prints plain text; run_cli may raise if unparsable, handle below
        out["version"] = str(help_env)[:80]
    except LcedaError:
        pass
    try:
        proc = subprocess.run([exe, "--help"], capture_output=True, timeout=timeout)
        text = proc.stdout.decode("utf-8", "replace")
        for line in text.splitlines():
            if "JLCEDA" in line or "嘉立创" in line:
                out["version"] = line.strip()
                break
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        env = run_cli(["session", "list"], exe=exe, timeout=timeout)
        sessions = env.get("value") or []
        if isinstance(sessions, list):
            out["sessions"] = [
                {
                    "sessionId": s.get("sessionId"),
                    "headless": s.get("headless"),
                    "origin": s.get("origin"),
                    "path": s.get("path"),
                    "status": s.get("status"),
                    "title": s.get("title"),
                }
                for s in sessions
                if isinstance(s, dict)
            ]
        out["ok"] = True
    except LcedaError as exc:
        out["error"] = str(exc)
    return out


class Session:
    """A live editor session opened via the CLI."""

    def __init__(self, session_id, path=None, mode=None, headless=True, exe=None):
        self.id = session_id
        self.path = path
        self.mode = mode
        self.headless = headless
        self.exe = exe
        self.closed = False

    def invoke(self, js_code, args=None, timeout=120, fn=None):
        """Run a JS body inside the editor and return the envelope `value`."""
        prefix = ""
        if args is not None:
            prefix = "const __ARGS = " + json.dumps(args, ensure_ascii=True) + ";\n"
        fd, tmp = tempfile.mkstemp(prefix="revguard_", suffix=".js")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(prefix + js_code)
            env = run_cli(
                [
                    "invoke",
                    "--session",
                    self.id,
                    "--code-file",
                    tmp,
                    "--timeout",
                    str(int(timeout * 1000)),
                ]
                + (["--fn", fn] if fn else []),
                exe=self.exe,
                timeout=timeout + 30,
            )
            return env.get("value")
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def invoke_file(self, js_path, args=None, timeout=120, fn=None):
        code = Path(js_path).read_text(encoding="utf-8")
        return self.invoke(code, args=args, timeout=timeout, fn=fn)

    def close(self, destroy=True, abort=False):
        if self.closed:
            return None
        cmd = ["session", "abort" if abort else "close", "--session", self.id]
        if destroy and not abort:
            cmd.append("--destroy")
        try:
            env = run_cli(cmd, exe=self.exe, timeout=30)
        except LcedaError:
            self.closed = True
            raise
        self.closed = True
        return env.get("value")


def open_project(path, headless=True, mode=None, exe=None, timeout=90):
    """Open a project (or a bare editor when path is None) and return a Session."""
    args = ["open", "--headless", "true" if headless else "false"]
    if path:
        args += ["--path", str(Path(path).resolve())]
    if mode:
        args += ["--mode", mode]
    env = run_cli(args, exe=exe, timeout=timeout)
    value = env.get("value") or {}
    sid = value.get("sessionId")
    if not sid:
        raise LcedaError(f"lceda-pro open 未返回 sessionId: {env}", payload=env)
    return Session(
        sid,
        path=value.get("path"),
        mode=value.get("mode"),
        headless=value.get("headless", headless),
        exe=exe,
    )


def session_list(exe=None, timeout=30):
    env = run_cli(["session", "list"], exe=exe, timeout=timeout)
    value = env.get("value")
    return value if isinstance(value, list) else []
