#!/usr/bin/env python3
"""RevGuard 演示视频生成器（约 90 秒、1920×1080、30fps）。

用法（在仓库根目录，使用装好 pillow / imageio-ffmpeg / edge-tts 的 Python）：
    python scripts/make_video.py
可选参数：
    --workdir <目录>   音频缓存与临时文件目录（默认 ../video_work）
    --out <mp4>       输出路径（默认 docs/revguard-demo.mp4）
    --voice <名称>    edge-tts 音色（默认 zh-CN-XiaoxiaoNeural）
    --rate <值>       语速，例如 +0% / +15%（默认 +15%）
    --no-tts-cache    不用缓存，重新合成语音

说明：视频画面里的终端命令都会在本机真实执行（离线场景无需 EDA），
      输出取自真实 stdout；旁白由 edge-tts 合成（需联网，首次后走缓存）。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError as exc:  # pragma: no cover - 环境检查
    raise SystemExit("缺少 pillow：请用装好 pillow/imageio-ffmpeg/edge-tts 的 Python 运行本脚本。") from exc

try:
    import imageio_ffmpeg
except ImportError as exc:  # pragma: no cover - 环境检查
    raise SystemExit("缺少 imageio-ffmpeg：请先安装 imageio-ffmpeg。") from exc

REPO = Path(__file__).resolve().parents[1]
DEMO = REPO / "examples" / "demo"
W, H, FPS = 1920, 1080, 30
SR = 48000
BEAT_PAD = 0.32

BG = (10, 16, 30)
PANEL = (15, 24, 42)
PANEL2 = (20, 31, 52)
BORDER = (38, 54, 84)
TEXT = (226, 232, 240)
MUTED = (148, 163, 184)
TEAL = (45, 212, 191)
TEAL_DIM = (28, 92, 104)
CYAN = (56, 189, 248)
GREEN = (74, 222, 128)
GREEN_SOFT = (134, 239, 172)
RED = (248, 113, 113)
RED_SOFT = (252, 165, 165)
AMBER = (251, 191, 36)
PURPLE = (167, 139, 250)

FONT_SANS = "C:/Windows/Fonts/msyh.ttc"
FONT_SANS_B = "C:/Windows/Fonts/msyhbd.ttc"
FONT_MONO = "C:/Windows/Fonts/consola.ttf"
FONT_MONO_B = "C:/Windows/Fonts/consolab.ttf"

_FONTS: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _font(path: str, size: int):
    if not Path(path).exists():
        raise SystemExit(f"找不到字体：{path}（本脚本需要 Windows 的微软雅黑与 Consolas）")
    key = (path, size)
    if key not in _FONTS:
        _FONTS[key] = ImageFont.truetype(path, size)
    return _FONTS[key]


def font_sans(size: int):
    return _font(FONT_SANS, size)


def font_sans_b(size: int):
    return _font(FONT_SANS_B, size)


def font_mono(size: int):
    return _font(FONT_MONO, size)


def font_mono_b(size: int):
    return _font(FONT_MONO_B, size)


# ---------------------------------------------------------------------------
# 文本绘制 / 换行
# ---------------------------------------------------------------------------

TOKEN_RE = re.compile(r"[A-Za-z0-9_.\-/+]+|.")
HANG_PUNCT = "，。、；：！？）》”’,.!?;:)]}"


def wrap_tokens(text: str, font, max_w: float) -> list[str]:
    """按 token 换行（英文单词不拆开）。"""
    lines: list[str] = []
    cur = ""
    for tok in TOKEN_RE.findall(text):
        if tok == "\n":
            lines.append(cur.rstrip())
            cur = ""
            continue
        trial = cur + tok
        if font.getlength(trial) <= max_w or not cur:
            cur = trial
        elif tok in HANG_PUNCT and font.getlength(trial) <= max_w + 48:
            cur = trial
        else:
            lines.append(cur.rstrip())
            cur = tok if tok != " " else ""
    if cur.strip() or not lines:
        lines.append(cur.rstrip())
    return lines


def _char_font(ch: str, mono, cjk):
    return cjk if ord(ch) > 127 else mono


def mixed_len(text: str, mono, cjk) -> float:
    return sum(_char_font(ch, mono, cjk).getlength(ch) for ch in text)


def draw_mixed(draw, x: float, y: float, text: str, mono, cjk, color):
    cx = x
    for ch in text:
        f = _char_font(ch, mono, cjk)
        draw.text((cx, y), ch, font=f, fill=color)
        cx += f.getlength(ch)
    return cx


def wrap_mixed(text: str, mono, cjk, max_w: float) -> list[str]:
    """终端混合字体换行：ASCII 用等宽、其余用雅黑；尽量在空格处断行。"""
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        curw = 0.0
        for ch in para:
            cw = _char_font(ch, mono, cjk).getlength(ch)
            if cur and curw + cw > max_w:
                sp = cur.rfind(" ")
                if sp > 0 and ch != " " and len(cur) - sp <= 40:
                    head, tail = cur[:sp], cur[sp + 1:]
                else:
                    head, tail = cur, ""
                lines.append(head.rstrip())
                cur = (tail + ch) if ch != " " or tail else ""
                curw = mixed_len(cur, mono, cjk)
            else:
                cur += ch
                curw += cw
        lines.append(cur.rstrip())
    return lines or [""]


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _seg(t: float, t0: float, dur: float) -> float:
    if dur <= 0:
        return 1.0 if t >= t0 else 0.0
    return _clamp((t - t0) / dur)


# ---------------------------------------------------------------------------
# 收集真实输出
# ---------------------------------------------------------------------------


def _run(argv, cwd: Path, env_extra: dict | None = None, timeout: int = 240):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, timeout=timeout)


def capture_check(candidate: str, contract: str):
    """跑真实的 revguard check，把报告压成终端风格的几行。"""
    p = _run(
        [sys.executable, "-X", "utf8", "-m", "revguard", "check",
         "--baseline", "examples/demo/quick-baseline.json",
         "--candidate", "examples/demo/" + candidate,
         "--contract", "examples/demo/" + contract],
        REPO,
    )
    text = p.stdout.decode("utf-8", "replace")
    if not text.strip():
        raise RuntimeError("check 无输出：" + p.stderr.decode("utf-8", "replace")[:400])
    verdict = ""
    summary = ""
    failed: list[tuple[str, str]] = []
    in_failed = False
    for raw in text.splitlines():
        s = raw.strip()
        if "结论：" in s:
            v = s.split("结论：", 1)[1].replace("**", "").replace("❌ ", "").replace("✅ ", "").strip()
            verdict = v
        elif "检查项：" in s:
            summary = "检查项：" + s.split("检查项：", 1)[1]
        elif s.startswith("## 一、未通过项"):
            in_failed = True
        elif s.startswith("## ") and in_failed:
            in_failed = False
        elif in_failed and s.startswith("|") and not s.startswith("|---"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) >= 2 and cells[0] != "检查项":
                failed.append((cells[0], cells[1]))
    ok = verdict.startswith("PASS")
    out: list[tuple[str, tuple[int, int, int]]] = [
        ("结论：" + verdict, GREEN if ok else RED),
        (summary, CYAN),
    ]
    if failed:
        show_desc = len(failed) <= 2
        if not show_desc:
            out.append((f"未通过 {len(failed)} 项：", MUTED))
        for item, desc in failed:
            out.append(("× " + item, RED))
            if show_desc:
                short = desc if len(desc) <= 58 else desc[:57] + "…"
                out.append(("    " + short, MUTED))
    else:
        out.append(("√ 全部检查项通过", GREEN))
    return out


def capture_diff(candidate: str):
    p = _run(
        [sys.executable, "-X", "utf8", "-m", "revguard", "diff",
         "--baseline", "examples/demo/quick-baseline.json",
         "--candidate", "examples/demo/" + candidate],
        REPO,
    )
    text = p.stdout.decode("utf-8", "replace")
    out: list[tuple[str, tuple[int, int, int]]] = []
    for raw in text.splitlines():
        s = raw.rstrip()
        if not s:
            continue
        if s.startswith("=="):
            out.append((s, CYAN))
        elif s.startswith("PCB-原理图一致性"):
            after = s.split("→", 1)[-1].strip()
            out.append((s, GREEN if after == "一致" else MUTED))
        elif "→" in s:
            out.append((s, AMBER))
        else:
            out.append((s, TEXT))
    return out


def capture_build_demo():
    p = _run([sys.executable, "-X", "utf8", "scripts/build_demo.py"], REPO, timeout=180)
    text = p.stdout.decode("utf-8", "replace")
    if p.returncode != 0:
        raise RuntimeError("build_demo.py 失败：" + (text + p.stderr.decode("utf-8", "replace"))[-600:])
    out = []
    for raw in text.splitlines():
        s = raw.rstrip()
        if not s:
            continue
        if "PASS" in s:
            color = GREEN_SOFT
        elif "FAIL" in s:
            color = RED_SOFT
        else:
            color = TEXT
        out.append((s, color))
    return out


def capture_unittest():
    p = _run([sys.executable, "-X", "utf8", "-m", "unittest", "discover", "-s", "tests", "-t", "."], REPO, timeout=300)
    text = p.stdout.decode("utf-8", "replace") + "\n" + p.stderr.decode("utf-8", "replace")
    ran = ""
    status = ""
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("Ran ") and " test" in s:
            ran = s
        if s.startswith("OK"):
            status = s
    out = []
    if ran:
        out.append((ran, CYAN))
    if status:
        out.append((status, GREEN))
    if not out:
        raise RuntimeError("unittest 输出异常：" + text[-400:])
    return out


def capture_mcp_tools() -> list[str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "revguard", "mcp"],
        cwd=str(REPO), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding="utf-8",
    )
    try:
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        resp = json.loads(line)
        return [t["name"] for t in resp["result"]["tools"]]
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


# ---------------------------------------------------------------------------
# 脚本（旁白 + 画面定义）
# ---------------------------------------------------------------------------

MCP_BLURBS = {
    "revguard_doctor": "体检：lceda-pro CLI、版本与已打开的会话",
    "revguard_snapshot": "快照：无界面打开工程副本，抽取网表 / PCB / DRC",
    "revguard_init_contract": "合同：从基线快照生成改板合同",
    "revguard_check": "检查：按合同对比基线 / 候选，返回 PASS/FAIL 与报告",
    "revguard_diff": "差异：对比两个快照的网络 / 器件 / DRC 变化",
}


def build_beats() -> list[dict]:
    demo_lines = capture_build_demo()
    test_lines = capture_unittest()
    tool_names = capture_mcp_tools()
    mcp_rows = [(name, MCP_BLURBS.get(name, "")) for name in tool_names if name in MCP_BLURBS]
    if len(mcp_rows) != 5:
        raise RuntimeError(f"MCP tools/list 返回的工具不是 5 个：{tool_names}")

    check_cmd = ("python -m revguard check --baseline examples/demo/quick-baseline.json "
                 "--candidate examples/demo/{cand} --contract examples/demo/{contract}")
    beats: list[dict] = []

    beats.append(dict(
        kind="title",
        text="这是 RevGuard 改板守门员，给 AI 改板加一道可验证的门禁。",
    ))

    beats.append(dict(
        kind="bullets",
        heading="AI 能改板，然后呢？",
        accent=AMBER,
        items=[
            ("料号被换了？", "supplierPart 改了，BOM 和成本都变了"),
            ("网络被动过？", "引脚离开或新增，原理图不再是原来那份"),
            ("新的 DRC？", "新增违规混进旧告警里，谁来拦？"),
            ("一致性破了？", "PCB 与原理图网表是否还对得上？"),
        ],
        text="AI 能改原理图和 PCB 了，可改完对不对？料号、网络、DRC，人眼很难核对。",
    ))

    beats.append(dict(
        kind="flow",
        heading="五步流程：快照 → 合同 → 改板 → 快照 → 检查",
        steps=[
            ("01", "基线快照", "lceda-pro 无界面抽取"),
            ("02", "改板合同", "锁定网络/器件/封装/料号"),
            ("03", "AI 改板", "Agent 按需求修改工程"),
            ("04", "候选快照", "改完再抽一份快照"),
            ("05", "门禁检查", "逐项 PASS / FAIL 出报告"),
        ],
        callout="RevGuard 只验不改：改板由 Agent / 用户完成，判定由合同完成",
        text="流程五步：基线快照、改板合同、AI 改板、候选快照、门禁检查。",
    ))

    beats.append(dict(
        kind="kpi",
        heading="真实案例：快速入门工程",
        cards=[("33", "器件", TEAL), ("16", "网络", CYAN), ("117", "项基线检查", PURPLE)],
        note="样例：quickstart.eprj2 · 基线 examples/demo/quick-baseline.json",
        text="真实案例：这份基线有 33 个器件、16 个网络。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(
            cmd=check_cmd.format(cand="quick-baseline.json", contract="quickstart-minimal.json"),
            out=capture_check("quick-baseline.json", "quickstart-minimal.json"),
        )],
        text="基线自检，117 项全过。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(
            cmd=check_cmd.format(cand="quick-bad-supplier.snapshot.json", contract="quickstart-minimal.json"),
            out=capture_check("quick-bad-supplier.snapshot.json", "quickstart-minimal.json"),
        )],
        text="把 R1 料号改成 C9999999，立刻 FAIL：保留料号 R1 未通过。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(
            cmd=check_cmd.format(cand="quick-bad-rename.snapshot.json", contract="quickstart-minimal.json"),
            out=capture_check("quick-bad-rename.snapshot.json", "quickstart-minimal.json"),
        )],
        text="再把 R1 改成 R99，同样 FAIL：网络、器件、封装、料号五项全被点名。",
    ))

    beats.append(dict(
        kind="bullets",
        heading="更微妙的是导入变更",
        accent=CYAN,
        items=[
            ("原理图改好了", "网表与器件已符合目标"),
            ("PCB 必须同步", "Import Changes 之后还要过一致性检查"),
            ("DRC 不能变多", "间距与遗留规则要靠合同显式豁免"),
        ],
        text="更微妙的是导入变更：原理图修好了，PCB 必须同步。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(
            cmd=check_cmd.format(cand="quick-fixed.snapshot.json", contract="quickstart-minimal.json"),
            out=capture_check("quick-fixed.snapshot.json", "quickstart-minimal.json"),
        )],
        text="最小合同要求不新增 DRC，结果 FAIL：多了 9 条间距违规。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(
            cmd=check_cmd.format(cand="quick-fixed.snapshot.json", contract="quickstart-import-strict.json"),
            out=capture_check("quick-fixed.snapshot.json", "quickstart-import-strict.json"),
        )],
        text="严格合同要求清零：117 项过，两项未过。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(
            cmd=check_cmd.format(cand="quick-fixed.snapshot.json", contract="quickstart-import-accepted.json"),
            out=capture_check("quick-fixed.snapshot.json", "quickstart-import-accepted.json"),
        )],
        text="豁免合同写明 7 条间距、4 条遗留，才 PASS 119 项。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(
            cmd="python -m revguard diff --baseline examples/demo/quick-baseline.json --candidate examples/demo/quick-fixed.snapshot.json",
            out=capture_diff("quick-fixed.snapshot.json"),
        )],
        text="diff 显示：PCB 违规 1 条变 11 条，新增 9 修复 1，一致性变好。",
    ))

    beats.append(dict(
        kind="mcp",
        heading="MCP Server：五个工具，Agent 直接调用",
        rows=mcp_rows,
        text="也是 MCP 服务器：体检、快照、合同、检查、差异五个工具。",
    ))

    beats.append(dict(
        kind="skill",
        heading="Agent Skill：契约先行的六步工作流",
        steps=[
            ("a", "体检", "确认 lceda-pro CLI 可用"),
            ("b", "基线快照", "抽取网表、PCB、DRC"),
            ("c", "生成改板合同", "锁定网络、器件、封装、料号"),
            ("d", "改板 + 候选快照", "Agent 改完后再快照"),
            ("e", "守门检查", "逐项 PASS / FAIL 出报告"),
            ("f", "读报告并汇报", "放行必须明示并留痕"),
        ],
        callout="不得静默放宽阈值、删除 preserve 项或添加豁免；放行必须说明理由",
        text="也是 Agent Skill：契约先行、六步工作流，不许偷偷放宽门禁。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(cmd="python scripts/build_demo.py", out=demo_lines)],
        text="六个演示案例一键生成，离线可复现，不用打开 EDA。",
    ))

    beats.append(dict(
        kind="term",
        stages=[dict(cmd="python -X utf8 -m unittest discover -s tests -t .", out=test_lines)],
        text="77 项测试，76 过，1 项真机测试默认跳过。",
    ))

    beats.append(dict(
        kind="outro",
        text="RevGuard 改板守门员，让每一次 AI 改板都有据可查。",
    ))

    return beats


# ---------------------------------------------------------------------------
# 画面基座
# ---------------------------------------------------------------------------

_BG_GRAD = None


def make_bg():
    global _BG_GRAD
    if _BG_GRAD is None:
        top = (10, 16, 30)
        bottom = (15, 27, 50)
        grad = Image.new("RGB", (1, H))
        gp = grad.load()
        for y in range(H):
            f = y / (H - 1)
            gp[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * f) for i in range(3))
        _BG_GRAD = grad.resize((W, H))
    return _BG_GRAD.copy()


def draw_header(d: ImageDraw.ImageDraw):
    d.rounded_rectangle((96, 40, 156, 100), radius=16, fill=TEAL)
    d.text((126, 70), "RG", font=font_sans_b(28), fill=BG, anchor="mm")
    d.text((176, 44), "RevGuard 改板守门员", font=font_sans_b(32), fill=TEXT)
    right = "真实终端输出 · 离线可复现"
    rf = font_sans(24)
    d.text((1824 - rf.getlength(right), 52), right, font=rf, fill=MUTED)
    d.line((96, 118, 1824, 118), fill=BORDER, width=1)


def draw_subtitle(d: ImageDraw.ImageDraw, text: str):
    d.rounded_rectangle((96, 876, 1824, 1040), radius=22, fill=(10, 18, 34), outline=(34, 52, 82), width=2)
    font = font_sans(40)
    lines = wrap_tokens(text, font, 1620)
    lh = 54
    total_h = len(lines) * lh
    y = 958 - total_h // 2 + 4
    for i, ln in enumerate(lines[:2]):
        w = font.getlength(ln)
        d.text((W / 2 - w / 2, y + i * lh), ln, font=font, fill=TEXT)


def draw_progress_track(d: ImageDraw.ImageDraw):
    d.rounded_rectangle((120, 822, 1800, 827), radius=2, fill=(26, 40, 64))


def draw_progress(d: ImageDraw.ImageDraw, progress: float):
    x0, x1, y = 120, 1800, 822
    w = int((x1 - x0) * _clamp(progress))
    if w > 0:
        d.rounded_rectangle((x0, y, x0 + max(w, 6), y + 5), radius=2, fill=TEAL)


def draw_term_chrome(d: ImageDraw.ImageDraw):
    for i, c in enumerate(((248, 113, 113), (251, 191, 36), (74, 222, 128))):
        cx = 144 + i * 34
        cy = 176
        d.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), fill=c)
    t = "Windows PowerShell"
    f = font_sans(24)
    d.text((W / 2 - f.getlength(t) / 2, 160), t, font=f, fill=MUTED)
    d.line((140, 202, 1780, 202), fill=BORDER, width=1)


def draw_title(d: ImageDraw.ImageDraw):
    kicker = "嘉立创 AI 驱动硬件开发工具大赛 · 参赛作品演示"
    f = font_sans(26)
    kw = f.getlength(kicker)
    d.rounded_rectangle((W / 2 - kw / 2 - 32, 110, W / 2 + kw / 2 + 32, 166), radius=28,
                        fill=(16, 34, 54), outline=(40, 90, 110), width=2)
    d.text((W / 2, 138), kicker, font=f, fill=(153, 246, 228), anchor="mm")
    d.text((W / 2, 330), "RevGuard", font=font_sans_b(150), fill=TEAL, anchor="mm")
    d.text((W / 2, 500), "改板守门员", font=font_sans_b(92), fill=TEXT, anchor="mm")
    d.rounded_rectangle((W / 2 - 110, 580, W / 2 + 110, 588), radius=4, fill=CYAN)
    d.text((W / 2, 652), "给 AI 改板 / 改原理图 / 导入变更，加一道可验证的门禁",
           font=font_sans(38), fill=MUTED, anchor="mm")
    pills = ["Agent Skill", "MCP Server", "纯标准库 CLI"]
    pf = font_sans_b(28)
    widths = [pf.getlength(p) + 56 for p in pills]
    total = sum(widths) + 24 * (len(pills) - 1)
    x = W / 2 - total / 2
    for p, w in zip(pills, widths):
        d.rounded_rectangle((x, 722, x + w, 782), radius=30, fill=(16, 34, 54), outline=TEAL_DIM, width=2)
        d.text((x + w / 2, 752), p, font=pf, fill=(153, 246, 228), anchor="mm")
        x += w + 24


def draw_outro(d: ImageDraw.ImageDraw):
    d.text((W / 2, 236), "RevGuard 改板守门员", font=font_sans_b(92), fill=TEAL, anchor="mm")
    d.text((W / 2, 356), "让每一次 AI 改板都有据可查", font=font_sans(42), fill=TEXT, anchor="mm")
    d.rounded_rectangle((W / 2 - 90, 424, W / 2 + 90, 430), radius=3, fill=CYAN)
    pills = ["开源 MIT", "纯标准库 · 离线可复现", "77 项测试"]
    pf = font_sans_b(27)
    widths = [pf.getlength(p) + 52 for p in pills]
    total = sum(widths) + 24 * (len(pills) - 1)
    x = W / 2 - total / 2
    for p, w in zip(pills, widths):
        d.rounded_rectangle((x, 480, x + w, 538), radius=29, fill=(16, 34, 54), outline=TEAL_DIM, width=2)
        d.text((x + w / 2, 509), p, font=pf, fill=(153, 246, 228), anchor="mm")
        x += w + 24
    d.text((W / 2, 640), "#嘉立创EDA AI生态热身赛", font=font_sans_b(54), fill=(253, 224, 71), anchor="mm")
    d.text((W / 2, 744), "仓库地址：github.com/<你的账号>/revguard（发布前替换占位）",
           font=font_sans(28), fill=MUTED, anchor="mm")


def make_base(beat: dict):
    img = make_bg()
    d = ImageDraw.Draw(img)
    kind = beat["kind"]
    if kind == "title":
        draw_title(d)
    elif kind == "outro":
        draw_outro(d)
    else:
        draw_header(d)
        d.rounded_rectangle((96, 140, 1824, 836), radius=24, fill=PANEL, outline=BORDER, width=2)
        heading = beat.get("heading")
        if heading:
            d.text((144, 176), heading, font=font_sans_b(40), fill=TEXT)
        if kind == "term":
            draw_term_chrome(d)
        draw_progress_track(d)
    draw_subtitle(d, beat["text"])
    return img


# ---------------------------------------------------------------------------
# 各视觉的动态绘制
# ---------------------------------------------------------------------------


def make_term_drawer(beat: dict, dur: float):
    mono = font_mono(27)
    cjk = font_sans(27)
    X0, Y0, LH = 140, 216, 45
    avail_w = 1824 - X0 - 40
    prompt = "PS revguard> "
    pw = mono.getlength(prompt)

    stages = []
    for st in beat["stages"]:
        cmd = st["cmd"]
        cmd_lines = wrap_mixed(cmd, mono, cjk, avail_w - pw)
        groups = []
        for text, color in st["out"]:
            rows = wrap_mixed(text, mono, cjk, avail_w - 12)
            groups.append((rows, color))
        stages.append(dict(cmd=cmd, cmd_lines=cmd_lines, groups=groups))

    timing = []
    for st in stages:
        n_cmd = len(st["cmd"])
        type_dur = min(1.0, max(0.40, n_cmd * 0.011))
        n_groups = len(st["groups"])
        out_dur = min(1.5, max(0.25, n_groups * 0.17))
        timing.append((type_dur, out_dur))

    total_anim = sum(td + od + 0.30 for td, od in timing)
    scale = 1.0
    if total_anim > max(dur - 0.25, 0.4):
        scale = max(dur - 0.25, 0.4) / total_anim

    t_cur = 0.15
    for st, (td, od) in zip(stages, timing):
        st["type0"] = t_cur
        st["type_dur"] = td * scale
        t_cur += td * scale
        st["out0"] = t_cur
        st["out_dur"] = od * scale
        t_cur += od * scale + 0.30 * scale

    row_cursor = 0
    for st in stages:
        st["cmd_row"] = row_cursor
        row_cursor += len(st["cmd_lines"])
        st["group_rows"] = []
        for rows, color in st["groups"]:
            st["group_rows"].append((row_cursor, rows, color))
            row_cursor += len(rows)
        row_cursor += 1
    if row_cursor > 13:
        print(f"WARN: 终端行数 {row_cursor} 超出面板（{beat['text'][:20]}…）", file=sys.stderr)

    def draw(img, t, dur, progress):
        d = ImageDraw.Draw(img)
        for st in stages:
            base_y = Y0 + st["cmd_row"] * LH
            prog = _seg(t, st["type0"], st["type_dur"])
            typed = int(round(len(st["cmd"]) * prog))
            prefix = st["cmd"][:typed]
            plines = wrap_mixed(prefix, mono, cjk, avail_w - pw) if prefix else [""]
            for li, ln in enumerate(st["cmd_lines"]):
                y = base_y + li * LH
                if li == 0:
                    draw_mixed(d, X0, y, prompt, mono, cjk, TEAL)
                if li < len(plines) and plines[li]:
                    draw_mixed(d, X0 + pw, y, plines[li], mono, cjk, TEXT)
            # 光标
            if st["type0"] <= t < st["out0"] + 0.12:
                li = min(len(plines) - 1, len(st["cmd_lines"]) - 1)
                y = base_y + li * LH
                cx = X0 + pw + mixed_len(plines[li], mono, cjk)
                if prog < 1 or int(t * 5) % 2 == 0:
                    d.rectangle((cx, y + 4, cx + 13, y + 32), fill=TEAL)
            for gi, (grow, rows, color) in enumerate(st["group_rows"]):
                rt = st["out0"] + st["out_dur"] * gi / max(1, len(st["group_rows"]))
                if t < rt:
                    continue
                for ri, rtext in enumerate(rows):
                    yy = Y0 + (grow + ri) * LH
                    draw_mixed(d, X0 + 4, yy, rtext, mono, cjk, color)
        draw_progress(d, progress)

    return draw


def make_bullets_drawer(beat: dict, dur: float):
    title_font = font_sans_b(36)
    desc_font = font_sans(26)
    accent = beat.get("accent", TEAL)
    items = beat["items"]
    n = len(items)

    def draw(img, t, dur, progress):
        d = ImageDraw.Draw(img)
        y0, step, h = 272, 108, 90
        for i, (title, desc) in enumerate(items):
            rt = 0.25 + i * (dur * 0.45 / max(1, n))
            if t < rt:
                continue
            k = _seg(t, rt, 0.28)
            off = int(26 * (1 - k))
            y = y0 + i * step
            d.rounded_rectangle((150 + off, y, 1770 + off, y + h), radius=18,
                                fill=PANEL2, outline=BORDER, width=1)
            d.rounded_rectangle((150 + off, y, 161 + off, y + h), radius=5, fill=accent)
            d.text((200 + off, y + h / 2), str(i + 1), font=font_sans_b(30), fill=accent, anchor="lm")
            tw = title_font.getlength(title)
            d.text((250 + off, y + h / 2), title, font=title_font, fill=TEXT, anchor="lm")
            d.text((250 + tw + 26 + off, y + h / 2 + 2), desc, font=desc_font, fill=MUTED, anchor="lm")
        draw_progress(d, progress)

    return draw


def make_flow_drawer(beat: dict, dur: float):
    steps = beat["steps"]
    n = len(steps)
    boxw, gap, bh = 280, 45, 240
    total = n * boxw + (n - 1) * gap
    x0 = (W - total) // 2
    ytop = 300

    def draw(img, t, dur, progress):
        d = ImageDraw.Draw(img)
        for i, (num, stitle, ssub) in enumerate(steps):
            rt = 0.25 + i * (dur * 0.5 / n)
            if t < rt:
                continue
            k = _seg(t, rt, 0.3)
            off = int(20 * (1 - k))
            x = x0 + i * (boxw + gap)
            y = ytop + off
            d.rounded_rectangle((x, y, x + boxw, y + bh), radius=22, fill=PANEL2, outline=TEAL_DIM, width=2)
            d.ellipse((x + boxw / 2 - 28, y + 24, x + boxw / 2 + 28, y + 80),
                      fill=(16, 60, 66), outline=TEAL, width=2)
            d.text((x + boxw / 2, y + 52), num, font=font_mono_b(28), fill=TEAL, anchor="mm")
            d.text((x + boxw / 2, y + 122), stitle, font=font_sans_b(30), fill=TEXT, anchor="mm")
            sub_lines = wrap_tokens(ssub, font_sans(20), boxw - 36)
            for li, ln in enumerate(sub_lines[:2]):
                d.text((x + boxw / 2, y + 170 + li * 28), ln, font=font_sans(20), fill=MUTED, anchor="mm")
            if i < n - 1:
                ax = x + boxw + gap / 2
                ay = ytop + bh / 2
                d.text((ax, ay), "→", font=font_sans_b(34), fill=TEAL, anchor="mm")
        if t >= dur * 0.55:
            d.rounded_rectangle((200, 610, 1720, 706), radius=20,
                                fill=(14, 40, 44), outline=(30, 90, 90), width=2)
            d.text((W / 2, 658), beat["callout"], font=font_sans_b(32), fill=TEAL, anchor="mm")
        draw_progress(d, progress)

    return draw


def make_kpi_drawer(beat: dict, dur: float):
    cards = beat["cards"]
    cw, ch, gap = 430, 250, 66
    total = len(cards) * cw + (len(cards) - 1) * gap
    x0 = (W - total) // 2
    ytop = 310

    def draw(img, t, dur, progress):
        d = ImageDraw.Draw(img)
        for i, (value, label, color) in enumerate(cards):
            rt = 0.25 + i * 0.28
            if t < rt:
                continue
            x = x0 + i * (cw + gap)
            y = ytop
            d.rounded_rectangle((x, y, x + cw, y + ch), radius=24, fill=PANEL2, outline=BORDER, width=2)
            frac = _seg(t, rt, 0.5)
            try:
                shown = str(int(round(float(value) * frac)))
            except ValueError:
                shown = value
            d.text((x + cw / 2, y + 106), shown, font=font_sans_b(96), fill=color, anchor="mm")
            d.text((x + cw / 2, y + 200), label, font=font_sans(32), fill=MUTED, anchor="mm")
        if t >= 0.9:
            d.text((W / 2, 640), beat["note"], font=font_sans(26), fill=MUTED, anchor="mm")
        draw_progress(d, progress)

    return draw


def make_mcp_drawer(beat: dict, dur: float):
    rows = beat["rows"]

    def draw(img, t, dur, progress):
        d = ImageDraw.Draw(img)
        y0, h, step = 252, 82, 96
        for i, (name, blurb) in enumerate(rows):
            rt = 0.2 + i * 0.16
            if t < rt:
                continue
            k = _seg(t, rt, 0.25)
            off = int(20 * (1 - k))
            y = y0 + i * step
            d.rounded_rectangle((150 + off, y, 1770 + off, y + h), radius=16,
                                fill=PANEL2, outline=BORDER, width=1)
            draw_mixed(d, 186 + off, y + (h - 30) / 2 + 1, name, font_mono(27), font_sans(27), TEAL)
            d.text((700 + off, y + h / 2), blurb, font=font_sans(27), fill=TEXT, anchor="lm")
        draw_progress(d, progress)

    return draw


def make_skill_drawer(beat: dict, dur: float):
    steps = beat["steps"]
    cw, ch, gx, gy = 510, 148, 36, 28
    x0 = (W - (3 * cw + 2 * gx)) // 2
    y0 = 250

    def draw(img, t, dur, progress):
        d = ImageDraw.Draw(img)
        for i, (letter, title, sub) in enumerate(steps):
            rt = 0.15 + i * 0.14
            if t < rt:
                continue
            k = _seg(t, rt, 0.25)
            off = int(18 * (1 - k))
            x = x0 + (i % 3) * (cw + gx)
            y = y0 + (i // 3) * (ch + gy) + off
            d.rounded_rectangle((x, y, x + cw, y + ch), radius=20, fill=PANEL2, outline=BORDER, width=2)
            d.ellipse((x + 22, y + 22, x + 72, y + 72), fill=(16, 60, 66), outline=TEAL, width=2)
            d.text((x + 47, y + 47), letter, font=font_mono_b(26), fill=TEAL, anchor="mm")
            d.text((x + 90, y + 42), title, font=font_sans_b(28), fill=TEXT, anchor="lm")
            d.text((x + 90, y + 98), sub, font=font_sans(21), fill=MUTED, anchor="lm")
        if t >= dur * 0.5:
            d.rounded_rectangle((150, 630, 1770, 724), radius=20,
                                fill=(46, 30, 12), outline=(120, 82, 16), width=2)
            d.text((W / 2, 677), beat["callout"], font=font_sans_b(29), fill=(253, 230, 138), anchor="mm")
        draw_progress(d, progress)

    return draw


def make_drawer(beat: dict, dur: float):
    kind = beat["kind"]
    if kind == "term":
        inner = make_term_drawer(beat, dur)
    elif kind == "bullets":
        inner = make_bullets_drawer(beat, dur)
    elif kind == "flow":
        inner = make_flow_drawer(beat, dur)
    elif kind == "kpi":
        inner = make_kpi_drawer(beat, dur)
    elif kind == "mcp":
        inner = make_mcp_drawer(beat, dur)
    elif kind == "skill":
        inner = make_skill_drawer(beat, dur)
    elif kind in ("title", "outro"):
        inner = None
    else:
        raise ValueError(f"未知画面类型：{kind}")

    def draw(img, t, dur, progress):
        if inner is not None:
            inner(img, t, dur, progress)

    return draw


# ---------------------------------------------------------------------------
# 语音合成与音频
# ---------------------------------------------------------------------------


def make_audio(beats: list[dict], workdir: Path, voice: str, rate: str, use_cache: bool):
    audio_dir = workdir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    async def _synth_all():
        import edge_tts
        for i, b in enumerate(beats):
            key = hashlib.sha1(f"{voice}|{rate}|{b['text']}".encode("utf-8")).hexdigest()[:16]
            mp3 = audio_dir / f"{key}.mp3"
            if use_cache and mp3.exists() and mp3.stat().st_size > 1500:
                b["_mp3"] = mp3
                continue
            last_err = None
            for attempt in range(3):
                try:
                    kwargs = {"voice": voice}
                    if rate:
                        kwargs["rate"] = rate
                    comm = edge_tts.Communicate(b["text"], **kwargs)
                    await comm.save(str(mp3))
                    if mp3.exists() and mp3.stat().st_size > 1500:
                        last_err = None
                        break
                except Exception as exc:  # 网络抖动重试
                    last_err = exc
                    await asyncio.sleep(1.5 * (attempt + 1))
            if last_err is not None or not mp3.exists():
                raise RuntimeError(f"TTS 合成失败（第 {i + 1} 句）：{last_err}")
            b["_mp3"] = mp3

    asyncio.run(_synth_all())

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    combined = audio_dir / "narration.wav"
    beat_frames: list[int] = []
    beat_durs: list[float] = []
    with wave.open(str(combined), "wb") as outw:
        outw.setnchannels(2)
        outw.setsampwidth(2)
        outw.setframerate(SR)
        for b in beats:
            wav = audio_dir / (b["_mp3"].stem + ".wav")
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(b["_mp3"]),
                 "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(wav)],
                check=True,
            )
            with wave.open(str(wav), "rb") as r:
                nch, sw, fr, n = r.getnchannels(), r.getsampwidth(), r.getframerate(), r.getnframes()
                data = r.readframes(n)
            if nch != 2 or sw != 2 or fr != SR:
                raise RuntimeError(f"wav 格式异常：{wav}")
            audio_dur = n / SR
            bf = math.ceil((audio_dur + BEAT_PAD) * FPS)
            beat_frames.append(bf)
            beat_durs.append(bf / FPS)
            outw.writeframes(data)
            silence = bf * (SR // FPS) - n
            if silence > 0:
                outw.writeframes(b"\x00\x00\x00\x00" * silence)
    return ffmpeg, combined, beat_frames, beat_durs


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------


def render(beats, beat_frames, beat_durs, audio_wav: Path, out: Path, ffmpeg: str):
    total_frames = sum(beat_frames)
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", str(audio_wav),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
        "-movflags", "+faststart", "-shortest", str(out),
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    done = 0
    try:
        for i, (b, nframes, dur) in enumerate(zip(beats, beat_frames, beat_durs)):
            base = make_base(b)
            draw = make_drawer(b, dur)
            for k in range(nframes):
                img = base.copy()
                draw(img, k / FPS, dur, (done + k) / total_frames)
                proc.stdin.write(img.tobytes())
            done += nframes
            print(f"[{i + 1:02d}/{len(beats)}] {dur:5.2f}s  {b['text'][:28]}")
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "replace")
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError("ffmpeg 失败：" + err[-800:])
    except BrokenPipeError:
        err = proc.stderr.read().decode("utf-8", "replace")
        proc.kill()
        proc.wait()
        raise RuntimeError("ffmpeg 提前退出：" + err[-800:])


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成 RevGuard 演示视频")
    ap.add_argument("--workdir", default=str(REPO.parent / "video_work"), help="音频与临时目录")
    ap.add_argument("--out", default=str(REPO / "docs" / "revguard-demo.mp4"), help="输出 mp4")
    ap.add_argument("--voice", default="zh-CN-XiaoxiaoNeural")
    ap.add_argument("--rate", default="+15%")
    ap.add_argument("--no-tts-cache", action="store_true")
    args = ap.parse_args(argv)

    workdir = Path(args.workdir)
    out = Path(args.out)
    print("1/3 采集真实命令输出并合成旁白 …")
    beats = build_beats()
    ffmpeg, audio_wav, beat_frames, beat_durs = make_audio(
        beats, workdir, args.voice, args.rate, use_cache=not args.no_tts_cache)
    total = sum(beat_durs)
    print(f"    {len(beats)} 个分镜，预计时长 {total:.1f}s，共 {sum(beat_frames)} 帧 @ {FPS}fps")
    print("2/3 渲染并编码 …")
    render(beats, beat_frames, beat_durs, audio_wav, out, ffmpeg)
    size = out.stat().st_size
    print(f"3/3 完成：{out}（{total:.1f}s，{size / 1024 / 1024:.1f} MB）")


if __name__ == "__main__":
    main()
