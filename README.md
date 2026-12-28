# RevGuard · 改板守门员

> 给 AI 改板加一道可验证、可追溯的闸门。
>
> 参赛话题：**#嘉立创EDA AI生态热身赛**

RevGuard 是面向 **嘉立创EDA专业版（lceda-pro CLI）** 的改板验收工具：把「这次改板能接受吗」写成一份机器可校验的 **改板合同**，用真实工程快照对比基线与候选，逐项给出 **PASS / FAIL**、证据与评审报告。

报名赛道：**AI Agent 赛道**（Agent Skill + Workflow，模型经 DeepSeek Harness 等 Agent 宿主接入；CLI 与 MCP 作为工具层；报名立项已提交，审核中）。模型接入已验证 **2 家厂商**：DeepSeek `deepseek-flash` 与本地 llama.cpp 运行的 Qwen3-4B（详见第 7 节）。

---

## 1. 它解决什么问题

AI Agent 已经能通过嘉立创EDA 的 CLI 改原理图、改 BOM、跑 Import Changes 同步 PCB。但改完之后：

- **少看一眼**：某个网络少了一个引脚、BOM 料号被换、位号被改，肉眼 diff `.eprj2` 几乎看不出来；
- **说不清**：PCB 与原理图网表不一致、导入变更后冒出新的 DRC，是「这次改坏的」还是「基线本来就有的」？没有基线就没有答案；
- **没有证据**：评审时只有一句「我改好了」，没有可复核的检查清单和机器可读结果。

RevGuard 只做一件事：**守门**。它不替你改板，而是用评审人签过字的改板合同，对改板结果逐项验收。

## 2. 核心能力

| 能力 | 说明 |
|---|---|
| 工程快照 | 用临时副本 + `lceda-pro open --headless` 打开工程，抽取原理图网表 / PCB 器件焊盘网络 / 原理图与 PCB DRC / PCB-原理图一致性，归一化为 `revguard.snapshot/1` JSON。**原工程不会被修改**。 |
| 改板合同 | 从基线快照一键生成 `revguard.contract/1`：默认锁定全部网络 / 器件 / 封装 / BOM 料号，不允许新增 PCB DRC 违规与原理图 error；可按需放行指定网络/位号，或显式配置阈值与规则豁免。 |
| 门禁判定 | 逐项输出 PASS/FAIL、期望/实际、中文说明：合同保留项 + 改板意图 + 7 个 gates。退出码 `0`=PASS、`2`=FAIL、`1`=运行错误。 |
| 评审报告 | Markdown 报告（结论 / 未通过项 / 通过项 / 改动差异 / 一致性 / DRC 对比）+ 机器可读 `check.json`。 |
| 快照差异 | `diff` 对比两个快照的网络、器件、DRC 与一致性变化。 |
| MCP server | 5 个 stdio MCP 工具：`revguard_doctor`、`revguard_snapshot`、`revguard_init_contract`、`revguard_check`、`revguard_diff`。 |
| Agent Skill | `skills/revguard/SKILL.md`：把「取基线 → 签合同 → 改板 → 守门 → 读报告」的工作流交给 Agent。 |

## 3. 三个可运行测试案例

以下案例使用仓库内预采集的快照与合同，**无需安装嘉立创EDA 即可复现**；预期输出已写入 `examples/demo/*.report.md` 与 `*.check.json`。

先确认当前目录是仓库根目录，然后重建全部演示结果：

```powershell
python scripts/build_demo.py
```

应得到：

```text
quick-baseline-selfcheck   PASS  117/117  contract=quickstart-minimal
quick-bad-supplier         FAIL  116/117  contract=quickstart-minimal
quick-bad-rename           FAIL  112/117  contract=quickstart-minimal
quick-fixed-minimal        FAIL  116/117  contract=quickstart-minimal
quick-fixed-strict         FAIL  117/119  contract=quickstart-import-strict
quick-fixed-accepted       PASS  119/119  contract=quickstart-import-accepted
```

### 案例 1：无改动放行（基线自检）

基线工程 `examples/project/quickstart.eprj2`（嘉立创EDA 快速入门示例工程，33 个器件 / 16 个网络）在该工程上采集。

```powershell
python -m revguard check `
  --baseline  examples/demo/quick-baseline.json `
  --candidate examples/demo/quick-baseline.json `
  --contract  examples/demo/quickstart-minimal.json `
  --quiet
```

**预期**：`PASS (passed 117/117)`，退出码 0。

说明：默认最小合同是「不追旧账」——基线自身存在 1 处 PCB-原理图网表不一致与 1 条既有 PCB DRC，所以 `pcbSchematicNetlistMatch` 与 `maxPcbDrcViolations` 在 minimal 档不启用；合同只要求**不破坏既有网表/器件/封装/BOM，也不新增 PCB DRC 违规与原理图 error**。

### 案例 2：抓出改坏的候选（换料号 / 改位号）

**2a 换料号**：把 R1 的供应商料号改成错误值（`examples/demo/quick-bad-supplier.snapshot.json`）。

```powershell
python -m revguard check `
  --baseline  examples/demo/quick-baseline.json `
  --candidate examples/demo/quick-bad-supplier.snapshot.json `
  --contract  examples/demo/quickstart-minimal.json `
  --quiet
```

**预期**：`FAIL (passed 116/117)`，退出码 2。未通过项只有 `preserve.bomPart.R1`：
`器件 R1 料号被改：期望 C176465，实际 C9999999`。详见 `examples/demo/quick-bad-supplier.report.md`。

**2b 改位号**：把 R1 改名为 R99（`examples/demo/quick-bad-rename.snapshot.json`）。

```powershell
python -m revguard check `
  --baseline  examples/demo/quick-baseline.json `
  --candidate examples/demo/quick-bad-rename.snapshot.json `
  --contract  examples/demo/quickstart-minimal.json `
  --quiet
```

**预期**：`FAIL (passed 112/117)`，退出码 2。未通过 5 项：`保留网络 $1N6954`（R1.2 离开、R99.2 未授权新增）、`保留网络 VCC_IN`（R1.1 离开、R99.1 未授权新增）、`保留器件 R1`、`保留封装 R1`、`保留料号 R1`。详见 `examples/demo/quick-bad-rename.report.md`。

### 案例 3：导入原理图变更——同一候选，三份合同三种结论

候选执行 Import Changes，把 PCB 同步为与原理图一致（`examples/demo/quick-fixed.snapshot.json`）。导入后：

- PCB 与原理图网表：**由不一致变为一致**；
- PCB DRC：从基线 1 条变为 **11 条**（基线因 Import Changes 阻断未展开检查；评审确认其中 7 条 `safeClearance` 间距与 4 条 `Common` 未连接属于遗留问题）；
- 原理图网表 / 器件 / 封装 / BOM：无改动。

同一份候选快照，用三份合同分别判定：

```powershell
# 3a 默认最小合同：只看回归 → FAIL 116/117（gate.maxNewPcbViolations，新增 9 条不允许的违规签名）
python -m revguard check --baseline examples/demo/quick-baseline.json --candidate examples/demo/quick-fixed.snapshot.json --contract examples/demo/quickstart-minimal.json --quiet

# 3b 严格档：要求网表一致且 PCB DRC 清零 → FAIL 117/119（gate.maxNewPcbViolations 与 gate.maxPcbDrcViolations）
python -m revguard check --baseline examples/demo/quick-baseline.json --candidate examples/demo/quick-fixed.snapshot.json --contract examples/demo/quickstart-import-strict.json --quiet

# 3c 评审豁免档：豁免 safeClearance / Common，DRC 总数上限 11 → PASS 119/119
python -m revguard check --baseline examples/demo/quick-baseline.json --candidate examples/demo/quick-fixed.snapshot.json --contract examples/demo/quickstart-import-accepted.json --quiet
```

| 案例 | 合同 | 结论 | 通过/总数 | 关键失败或说明 |
|---|---|---|---|---|
| 3a | `quickstart-minimal` | FAIL | 116/117 | 新增 PCB DRC 违规 9 条，超过上限 0 |
| 3b | `quickstart-import-strict` | FAIL | 117/119 | 新增违规 9 条；PCB DRC 总数 11，上限 0 |
| 3c | `quickstart-import-accepted` | PASS | 119/119 | 评审已确认豁免 `safeClearance`、`Common` 两条规则，总数上限 11 |

> 3c 的 PASS 不是放水：豁免规则与阈值是**评审确认后显式写进合同**的；如果不认同豁免，用严格档的结果就是 FAIL。合同本身就是可审计的验收标准。

## 4. 安装与准备

**环境要求**

- Windows 10 / 11（x64）；实测 Python 3.12.4，要求 Python ≥ 3.10；
- 嘉立创EDA专业版 4.1.x（实测 `4.1.140.8cc86230`），自带 `lceda-pro` CLI；
- Python **无第三方依赖**，全部使用标准库。

**获取代码**

```powershell
git clone https://github.com/hyxyy666/revguard.git
cd revguard
```

**让 RevGuard 找到 lceda-pro**（按优先级）

1. 全局参数 `--exe <lceda-pro.exe 路径>`（注意要写在子命令**之前**，如 `python -m revguard --exe "D:\lceda-pro\lceda-pro.exe" snapshot ...`）；
2. 环境变量 `LCEDA_PRO_EXE=<完整路径>`；
3. 常见安装位置（`D:\lceda-pro\lceda-pro.exe`、`C:\Program Files\LCEDA Pro\lceda-pro.exe` 等）及 `PATH`。

```powershell
# Windows 终端建议（避免 GBK 中文乱码）
$env:PYTHONIOENCODING = 'utf-8'
python -X utf8 -m revguard doctor
```

`doctor` 返回 `lceda-pro` 版本、路径、当前会话列表与 `ok` 状态。离线案例不依赖 `doctor`。

## 5. 快速开始（真实工程）

```powershell
# 1) 基线快照：在临时副本上无界面打开，原工程不被修改（约 30–120 秒）
python -m revguard snapshot examples/project/quickstart.eprj2 -o baseline.json

# 2) 从基线生成改板合同（默认最小合同）
python -m revguard init-contract --snapshot baseline.json -o contract.json

# 3) 改板……（由人/Agent 通过嘉立创EDA 完成；然后对候选工程做快照）
python -m revguard snapshot path\to\edited.eprj2 -o candidate.json

# 4) 守门：输出报告与 JSON；退出码 0=PASS / 2=FAIL / 1=错误
python -m revguard check --baseline baseline.json --candidate candidate.json --contract contract.json `
  --json-out result.json --report report.md

# 5) 看差异
python -m revguard diff --baseline baseline.json --candidate candidate.json
```

**按需求放行改动**（生成合同时）：

| 参数 | 作用 |
|---|---|
| `--allow-change-nets "GND,VCC"` | 允许指定网络变化（不再锁定其引脚） |
| `--allow-change-refs "R1,C2"` | 允许指定位号的器件/封装/BOM 变化 |
| `--enable-pcb-match` / `--disable-pcb-match` | 是否要求 PCB 与原理图网表一致（默认跟随基线） |
| `--max-new-pcb-violations N` | 新增 PCB DRC 违规上限（默认 0） |
| `--max-pcb-drc-violations N` | PCB DRC 违规总数上限（默认不设） |
| `--max-new-schematic-errors N` | 新增原理图 error 上限（默认 0） |

更多合同语义、检查项 id、豁免规则与 JSON 结构见 [docs/合同参考.md](docs/合同参考.md)。

## 6. MCP 接入（给 AI Agent 用）

启动 stdio MCP server（`python -m revguard mcp` 需能导入 `revguard` 包：在仓库根目录运行，或设置 `PYTHONPATH`）：

```json
{
  "mcpServers": {
    "revguard": {
      "command": "python",
      "args": ["-m", "revguard", "mcp"],
      "cwd": "E:\\path\\to\\revguard",
      "env": { "LCEDA_PRO_EXE": "D:\\lceda-pro\\lceda-pro.exe" }
    }
  }
}
```

| 工具 | 用途 |
|---|---|
| `revguard_doctor` | 检查 lceda-pro CLI 版本、路径与会话 |
| `revguard_snapshot` | 对工程副本做快照（不改原工程） |
| `revguard_init_contract` | 从基线快照生成改板合同（支持放行网络/位号、覆盖 gates） |
| `revguard_check` | 按合同判定 PASS/FAIL，回传逐项检查、差异与 Markdown 报告 |
| `revguard_diff` | 对比两个快照的网表/器件/DRC/一致性差异 |

判定为 FAIL 属于正常业务结果：`revguard_check` 返回 `isError: false` 的文本内容，只有输入/环境错误才是 `isError: true`。

## 7. Agent Skill

[skills/revguard/SKILL.md](skills/revguard/SKILL.md) 是一份 Agent Skill：把 `skills/revguard/` 目录放进 Agent 宿主的技能发现路径后，Agent 在用户提出「改板 / 改原理图 / 跑 import changes / 验证改板是否引入回归 / 出改板评审报告」时，会按「`doctor` → 基线快照 → 生成合同 → 改板 → 候选快照 → `check` → 读报告修复」的流程作业。安全性要求也写在 Skill 里：不得静默放宽阈值放行失败门禁，必须向用户说明并修改合同。

**模型接入验证**：见 [docs/模型验证记录.md](docs/模型验证记录.md)——已接入 2 家模型厂商：

- **DeepSeek** `deepseek-flash`：在 DeepSeek Harness 中读取本 Skill 并驱动 RevGuard CLI 完成离线验证——坏料号样例 FAIL 116/117（退出码 2）、评审豁免样例 PASS 119/119（退出码 0）、diff 关键数字全部一致；主会话运行记录、独立子代理复核与 JSON / Markdown 产物归档在 `docs/model-verification/`；
- **Qwen** `Qwen3-4B`（GGUF `Q4_K_M`）：在本机 llama.cpp b9637 Vulkan（RTX 4070 Laptop，`-ngl 99`）上运行，由 OpenAI 兼容的受限工具循环驱动模型按本 Skill 自主调用 `version` / `doctor` / 两个 `check` / `diff`（3 轮、5 次工具调用、50.5 秒），结果一致（FAIL 116/117 退出码 2；PASS 119/119 退出码 0；diff 数字一致）；环境、复现步骤、记录与产物见 `docs/model-verification/qwen3-4b-local/`。

## 8. 测试与复验

```powershell
# 离线单元测试（无需 EDA）：84 项，通过 83、真实 EDA 测试 1 项默认跳过
$env:PYTHONIOENCODING = 'utf-8'
python -X utf8 -m unittest discover -s tests

# 重建演示结果（6 个案例，见第 3 节）
python scripts/build_demo.py

# 真实 EDA 端到端测试（会无界面打开 demo 工程副本，约数十秒）
$env:REVGUARD_E2E = '1'
python -X utf8 -m unittest tests.test_e2e_eda -v
```

目标验收表（逐条立项目标 / 证据 / 当前状态 / 复验方式）见 [docs/验收表.md](docs/验收表.md)。

### 演示视频

在线观看：[B 站 · RevGuard 改板守门员（BV1p6Suz6Efn）](https://www.bilibili.com/video/BV1p6Suz6Efn)（2026-12-25 投稿，已通过审核，可公开观看）。

仓库自带演示成片 [docs/revguard-demo.mp4](docs/revguard-demo.mp4)（96 秒，1920×1080，30fps，H.264 + AAC，中文合成语音旁白 + 屏幕字幕），17 个分镜全部取自本仓库真实命令输出（六个离线演示案例 + 单元测试），离线可复现。成片由 `scripts/make_video.py` 生成：画面中的终端命令每次都会在仓库根目录实际执行，旁白用 edge-tts 合成（首次需联网，之后走缓存）。

重新生成（需要 Python ≥ 3.10；视频依赖只装在独立 venv，不影响 revguard 的零依赖）：

```powershell
python -m venv .venv-video
.venv-video\Scripts\pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r scripts\requirements-video.txt
.venv-video\Scripts\python scripts\make_video.py
```

真人录制版分镜与口播稿（可选）见 [docs/演示视频脚本.md](docs/演示视频脚本.md)。

## 9. 目录结构

```text
revguard/
├─ revguard/                 # Python 包（纯标准库）
│  ├─ cli.py                 # 命令行：doctor/snapshot/init-contract/check/diff/mcp/version
│  ├─ lceda.py               # lceda-pro CLI 薄封装（open / invoke / session close）
│  ├─ snapshot.py            # 快照提取、解析与归一化
│  ├─ contract.py            # 改板合同生成与校验
│  ├─ gate.py                # 门禁判定与快照差异
│  ├─ report.py              # Markdown 报告
│  ├─ mcp.py                 # MCP stdio server（5 个工具）
│  └─ js/                    # 在 EDA 内执行的提取/演示改板脚本（必须保持纯 ASCII）
├─ tests/                    # 离线单元测试 + 可选真实 EDA 端到端测试
├─ examples/
│  ├─ project/quickstart.eprj2      # 嘉立创EDA 快速入门示例工程
│  └─ demo/                         # 预采集快照、合同、判定结果与报告
├─ scripts/build_demo.py     # 一键重建演示结果
├─ scripts/make_video.py     # 生成演示视频（真实命令输出 + 字幕 + 中文合成旁白）
├─ scripts/requirements-video.txt  # 仅生成视频用到的第三方库
├─ docs/                     # 合同参考、目标验收表、模型验证记录、演示视频脚本与成片 revguard-demo.mp4
│  └─ model-verification/    # 模型验证产物（DeepSeek 记录 + qwen3-4b-local/ 本地 Qwen 验证）
└─ skills/revguard/SKILL.md  # Agent Skill
```

## 10. 边界与限制

- RevGuard **只做验证与报告**，不改板、不做电路设计；快照来自 lceda-pro 的编辑器数据与 DRC 结果。
- 合同只能保证「合同里写下的约束被满足」，**不替代人工电气评审与实测**；豁免规则必须由评审人显式确认后写入合同。
- 合同在加载时做严格类型校验：未知 gate 键、非布尔开关、负数/非整数阈值、非法 `preserve`/`intent` 结构会以 `ValueError` 报出（CLI 退出码 1，错误信息带字段路径），不会静默生效。
- 实测环境为 Windows + 嘉立创EDA专业版 `4.1.140.8cc86230` + `.eprj2` 工程；`.eprj3` 未实测（路径解析已兼容 `.eprj3` 后缀）。
- 一次真实快照约 30–120 秒（无界面打开工程 + 执行提取脚本）；工具内默认超时 240 秒，可用 `--timeout` 或 MCP 的 `timeout` 参数调整。
- 快照与 check JSON 以 UTF-8 写出；在旧版 Windows 终端中请设置 `PYTHONIOENCODING=utf-8` 后用 `python -X utf8` 运行。

## 11. 许可与声明

- 许可证：MIT（见 [LICENSE](LICENSE)）。
- 本项目为赛事期间新立项、原创实现；示例工程来自嘉立创EDA 快速入门工程。
- 参赛话题：**#嘉立创EDA AI生态热身赛**
