---
name: revguard
description: "嘉立创EDA专业版改板守门员（RevGuard）。当用户要让 AI 修改或评审嘉立创EDA专业版工程（.eprj2/.eprj3）、改原理图网表/封装/BOM 料号、跑 Import Changes 同步 PCB 与原理图、验证改板是否引入回归、出改板评审报告或给出 PASS/FAIL 守门结论时使用本技能。"
---

# RevGuard 改板守门员

RevGuard 是嘉立创EDA专业版（`lceda-pro` CLI）的改板门禁：**基线快照 + 改板合同 + 候选快照 → 逐项 PASS/FAIL + 报告**。
本技能只做**验证与报告**，不改板。改板由 Agent 通过其他 EDA 工具完成，再把改好的工程交给本技能验收。

## 1. 适用 / 不适用

**适用**
- 用户要修改/评审嘉立创EDA专业版工程：原理图网表、器件位号、封装、BOM 料号、PCB 布局布线等任何改动之后要做回归验收。
- 跑 Import Changes（PCB 导入原理图变更）后，确认「PCB 与原理图一致、无新增 DRC」。
- 验证某次改动有没有破坏既有网表/封装/BOM；出改板评审报告或守门结论。

**不适用**
- 让 RevGuard 直接改板或设计电路——它只对比快照并报告。
- 非嘉立创EDA专业版工程，或没有 `lceda-pro` CLI 的环境（离线演示与自测除外，见 §6）。

## 2. 前置条件

- Python 3.10+（Windows 10/11），纯标准库，无需 `pip install`。
- 嘉立创EDA专业版 4.1.x，自带 `lceda-pro` CLI（`open --headless` / `invoke` / `session`）。
- 让 RevGuard 找到 `lceda-pro`，优先级：全局参数 `--exe <lceda-pro.exe 路径>` → 环境变量 `LCEDA_PRO_EXE` → 常见安装目录与 `PATH`。
  `--exe` 是**全局参数，必须写在子命令之前**：`python -m revguard --exe "D:\lceda-pro\lceda-pro.exe" snapshot ...`
- 在仓库根目录运行（`python -m revguard` 需能导入 `revguard` 包），或设置 `PYTHONPATH`。
- Windows 终端 UTF-8（防中文乱码）：
  ```powershell
  $env:PYTHONIOENCODING = 'utf-8'    # cmd: set PYTHONIOENCODING=utf-8
  ```

## 3. 标准工作流（6 步，PowerShell / 仓库根目录）

### a. 体检

```powershell
python -m revguard doctor
```

输出 JSON：`cli`（路径）、`version`、`sessions`（已打开的编辑器会话列表）、`ok`。`ok` 为 `false` 或退出码 1 时先解决环境（找不到 CLI 会报 `lceda-pro CLI 未找到`），不要硬跑快照。`doctor` 只查 `--help` 与 `session list`，不会打开工程。

### b. 基线快照

```powershell
python -m revguard snapshot examples/project/quickstart.eprj2 -o baseline.json
```

- 在**临时副本**上无界面打开工程并抽取：原理图网表/器件/封装/BOM 料号、PCB 器件焊盘网络、原理图与 PCB DRC、PCB-原理图一致性；归一化为 `revguard.snapshot/1` JSON。**原工程不会被修改**。
- 耗时约 30–120 秒，默认超时 240 秒，可加 `--timeout <秒>`。
- 其他选项：`--raw-out <raw.json>` 保存原始编辑器数据；`--session <会话id>` 复用已打开的会话（不复制工程，仍需照常给出 `<工程>` 位置参数）；`--quiet` 不打印摘要。`-o` 默认 `snapshot.json`。

### c. 生成改板合同

```powershell
python -m revguard init-contract --snapshot baseline.json -o contract.json
```

默认「最小改板」合同锁定：
- `preserve.nets`：基线的全部原理图网络，引脚集合必须保持（`allowAdd:false`、`allowRemove:false`）；
- `preserve.components`：全部器件必须存在；
- `preserve.footprints`：器件封装不变（只收录非空封装）；
- `preserve.bomParts`：器件 BOM 料号（`supplierPart`）不变（只收录非空料号）；
- `gates`：`maxNewPcbViolations:0`、`maxNewSchematicErrors:0`；`pcbSchematicNetlistMatch` 跟随基线一致性（基线不一致时为 `false`，不追旧账）；`maxPcbDrcViolations`、`maxNewSchematicWarnings` 不设上限；豁免规则为空；
- `intent` 为空；`id` 默认 `contract-<工程名>`；`title` 默认「最小改板：保持基线网表/封装/BOM/DRC 不变」。可加 `--id`、`--title`、`--description`。

成功时打印合同路径与「保留网络 N 个；保留器件 M 个；门禁: {...}」。

按需求放行改动（下列参数都写在 `init-contract` 子命令之后）：

| 参数 | 作用 |
|---|---|
| `--allow-change-nets "GND,VCC"` | 这些网络不再进 `preserve.nets`（该网络的增删不再被检查）；逗号分隔，兼容全角逗号 |
| `--allow-change-refs "R1,C2"` | 这些位号不再进 `preserve.components/footprints/bomParts` |
| `--enable-pcb-match` / `--disable-pcb-match` | 强制开启/关闭「PCB 与原理图网表一致」门禁（默认跟随基线） |
| `--max-new-pcb-violations N` | 新增 PCB DRC 违规上限（默认 0） |
| `--max-pcb-drc-violations N` | PCB DRC 违规总数上限（默认不设） |
| `--max-new-schematic-errors N` | 新增原理图 DRC error 上限（默认 0） |

更细的放行（`allowedPcbRules`、`allowedSchematicRules`、`maxNewSchematicWarnings`、`preserve.nets.<名>.allowAdd/allowRemove`、`intent`）CLI 没有开关，只能直接编辑 `contract.json`（schema 必须为 `revguard.contract/1`，格式错会以退出码 1 报输入错误），或走 MCP 的 `gates` 覆盖（见 §5）。任何放宽都必须先向用户说明理由（见 f）。

### d. 改板 + 候选快照

由用户/Agent 按需求修改工程（嘉立创EDA 或其他 EDA 工具；改板动作不由 RevGuard 执行），再把改后的工程快照成候选：

```powershell
python -m revguard snapshot path\to\edited.eprj2 -o candidate.json
```

- 基线与候选必须来自同一个工程谱系。
- 改动后重新出候选快照（覆盖 `candidate.json`）再判定。

### e. 守门检查

```powershell
python -m revguard check --baseline baseline.json --candidate candidate.json --contract contract.json --json-out result.json --report report.md
```

- 退出码：`0` = PASS；`2` = FAIL（**正常判定，不是错误**）；`1` = 运行错误（文件不存在、合同 JSON 非法、lceda-pro 调用失败等）。
- `--quiet` 只打印一行 `PASS (passed 119/119)` / `FAIL (passed 117/119)`；不加则把整份 Markdown 报告打印到 stdout。
- `--json-out` 写机器可读结果（`verdict`、`summary`、`checks[]` 含 `id/status/message/expected/actual`、`diff`、基线与候选摘要）；`--report` 写 Markdown 报告（自动建父目录）。
- 不传 `--contract` 时用的是**默认严格合同**：要求 PCB-原理图一致 + 不新增 PCB 违规 + 不新增原理图 error，即使基线自身不一致也 FAIL——正常流程请始终传 `--contract`。
- 注意：argparse 用法错误（如写错参数名）也以退出码 2 退出，并在 stderr 打 `usage:`；判断结果请看 stdout 的 PASS/FAIL 或 `result.json`，不要只看退出码。

### f. 读报告 → 修复 → 汇报；放行必须明示

`report.md` 的 5 个部分：
1. **一、未通过项**：表格（检查项 | 说明）——先读这里，按检查项标题/说明定位；
2. **二、通过项**：逐条 ✔（超过 60 条截断，其余在 `result.json`）；
3. **三、改动差异（原理图网表）**：新增/移除网络、变化网络、新增/移除器件、属性变化器件；
4. **四、PCB 与原理图网表一致性**：基线与候选是否一致、差异清单；
5. **五、DRC 对比**：PCB 与原理图 DRC 前后数量、新增/修复（消失）条目。

修复闭环：按未通过项定位到具体网络/器件/封装/料号/DRC/一致性 → 改板（回到 d）→ 重出 `candidate.json` → 重跑 check，直到 PASS。

PASS 后向用户汇报证据：结论、`passed/total`、合同 id 与标题、`report.md` / `result.json` 路径、主要改动差异（尤其被放行的改动）、以及任何豁免规则及理由。

放行规则（硬约束）：
- **不得**修改基线/候选快照或 `result.json` 来伪造 PASS。
- **不得**自行静默放宽阈值、删除 preserve 项或添加豁免规则。若要放行某条失败门禁，必须先向用户明示：哪条检查失败、原因、放宽方式（改哪个参数/字段）、风险；得到确认后再改合同，并把理由写进 `description`（或 `title`）留痕。
- 评审豁免要显式：例如 `examples/demo/quickstart-import-accepted.json` 写明「7 条 safeClearance 间距 + 4 条 Common 未连接为遗留问题」，显式豁免 `safeClearance`/`Common` 并给 PCB DRC 总数上限 11。
- 合同只保证「合同写下的约束被满足」，不替代人工电气评审与实测。

## 4. 合同与门禁语义速查

`contract.json` 结构（`revguard.contract/1`）：

| 字段 | 含义 | 默认（最小改板） |
|---|---|---|
| `preserve.nets.<网络名>` | `pins`（必须保留的引脚）+ `allowAdd` / `allowRemove` | 基线全部网络、全部引脚、均 false |
| `preserve.components` | 必须存在的器件位号 | 基线全部器件 |
| `preserve.footprints` | 位号 → 期望封装 `footprintName` | 基线非空封装 |
| `preserve.bomParts` | 位号 → 期望料号 `supplierPart` | 基线非空料号 |
| `intent.nets.<网络名>` | `requirePins`：这些引脚必须在网络上；`forbidPins`：不得在网络上 | 空，手改 JSON |
| `intent.componentsPresent` / `intent.componentsAbsent` | 必须存在 / 必须移除的位号 | 空，手改 JSON |
| `gates` | 7 个门禁（见下表） | 见 §3c |

7 个 gates（默认值取 `contract.py` 的 `DEFAULT_GATES`）：

| gate key | 默认 | 判定 | CLI 参数 |
|---|---|---|---|
| `pcbSchematicNetlistMatch` | `null`（生成合同时写为基线的 `consistency.match` 布尔值） | 为 true 时要求候选 `consistency.match` 为真 | `--enable-pcb-match` / `--disable-pcb-match` |
| `maxNewPcbViolations` | `0` | 新增签名的 PCB DRC 违规数 ≤ 上限 | `--max-new-pcb-violations` |
| `maxPcbDrcViolations` | `null` | 候选 PCB DRC 总数（`max(totalCount, len(violations))`）≤ 上限 | `--max-pcb-drc-violations` |
| `maxNewSchematicErrors` | `0` | 新增原理图 DRC error（type 为 error/fatalerror/fatal）≤ 上限 | `--max-new-schematic-errors` |
| `maxNewSchematicWarnings` | `null` | 新增原理图 DRC warn ≤ 上限 | 无，编辑 JSON / MCP |
| `allowedPcbRules` | `[]` | 计新增违规时按 `ruleName` 忽略这些规则 | 无，编辑 JSON / MCP |
| `allowedSchematicRules` | `[]` | 计新增 error/warn 时按 `rule` 忽略这些规则 | 无，编辑 JSON / MCP |

语义要点：
- 「新增」按**签名**比较：PCB 为 `(ruleName, errorType, obj1, obj2)`，原理图为 `(type, rule, objects)`；基线已有的同签名不算新增。
- `allowedPcbRules` 只影响「新增违规」计数，**不会**降低 `maxPcbDrcViolations` 看到的总数。
- 检查项 id 前缀：`preserve.net.*` / `preserve.component.*` / `preserve.footprint.*` / `preserve.bomPart.*` / `intent.*` / `gate.*`（如 `gate.maxNewPcbViolations`、`gate.pcbSchematicNetlistMatch`），在 `result.json` 的 `checks[].id` 中按前缀定位。
- 合同里 `preserve` 与 `intent` 的每一项都是一条检查；总检查数 = 合同检查 + 生效的门禁数。

## 5. MCP 方式（宿主已接入本 MCP 时优先用工具）

启动：`python -m revguard mcp`（stdio；每行一条 JSON-RPC 2.0，输入也接受 Content-Length 帧；`--exe` 同样要写在 `mcp` 之前，如 `python -m revguard --exe <lceda-pro 路径> mcp`）。协议版本支持 2024-11-05 / 2025-03-26 / 2025-06-18 / 2025-11-25。

| 工具 | 用途 | 必填参数（可选） |
|---|---|---|
| `revguard_doctor` | 检查 lceda-pro CLI 与编辑器会话 | 无 |
| `revguard_snapshot` | 生成工程快照（临时副本，不改原工程） | `project`（`out`, `rawOut`, `sessionId`, `timeout` 10–1800 默认 240） |
| `revguard_init_contract` | 从基线快照生成合同 | `snapshotPath`（`out`, `title`, `id`, `description`, `allowChangeNets[]`, `allowChangeRefs[]`, `enablePcbMatch`, `gates{}`） |
| `revguard_check` | 按合同判定 PASS/FAIL 并出报告 | `baseline`, `candidate`（`contract`, `report`, `jsonOut`） |
| `revguard_diff` | 对比两个快照的网表/器件/DRC/一致性差异 | `baseline`, `candidate`（`jsonOut`） |

- 与 CLI 的关系：同一套核心函数（`take_snapshot` / `make_contract`+`validate_contract` / `evaluate` / `diff_snapshots` / `render_report`），快照与合同文件完全通用——MCP 生成的 `baseline.snapshot.json`、`contract.json` 可直接给 CLI，反之亦然。真实 EDA 的调用、超时、错误语义也一致。
- 返回：`revguard_check` → `{result:{verdict, passed, failed, total, contractId, failedChecks(最多 50 条), reportPath, jsonOut}, reportMarkdown}`；`revguard_init_contract` → `{contractPath, contract, summary{preservedNets, preservedComponents, gates}}`；`revguard_snapshot` → 快照摘要 + `out` + `sessionId`；`revguard_diff` → `{diff, text}`。
- `revguard_check` 的 **FAIL 是正常判定：`isError` 为 `false`**，判读 `result.verdict`；只有输入/环境错误（文件不存在、合同非法、lceda-pro 失败等）才是 `isError: true`，文本为 `revguard 错误: ...`。未知工具名是 JSON-RPC 错误 `-32602`。
- `revguard_init_contract` 的 `gates` 只接受上表 7 个 gate key（其余忽略），所以规则豁免/警告阈值在 MCP 里可直接设；`intent` 仍需直接编辑合同 JSON。
- 省略输出路径时的默认值：MCP 快照写到工程旁的 `<工程名>.snapshot.json`（工程为目录时 `revguard.snapshot.json`）；合同写到快照旁的 `<快照名>.contract.json`。

## 6. 离线演示与自测（无需 EDA，仓库根目录执行）

```powershell
$env:PYTHONIOENCODING = 'utf-8'
python -m unittest discover -s tests        # 77 项测试 OK（skipped=1：真实 EDA 端到端测试默认跳过）
python scripts/build_demo.py                 # 重建 examples/demo 下的 6 个案例结果
```

`build_demo.py` 会重写 `examples/demo/*.check.json` 与 `*.report.md`（不碰合同与快照），预期输出：

```text
quick-baseline-selfcheck   PASS  117/117  contract=quickstart-minimal
quick-bad-supplier         FAIL  116/117  contract=quickstart-minimal
quick-bad-rename           FAIL  112/117  contract=quickstart-minimal
quick-fixed-minimal        FAIL  116/117  contract=quickstart-minimal
quick-fixed-strict         FAIL  117/119  contract=quickstart-import-strict
quick-fixed-accepted       PASS  119/119  contract=quickstart-import-accepted
```

可直接运行的案例（`--quiet` 只出结论行；退出码 0=PASS、2=FAIL）：

```powershell
# 1) 基线自检：PASS 117/117，退出码 0
python -m revguard check --baseline examples/demo/quick-baseline.json --candidate examples/demo/quick-baseline.json --contract examples/demo/quickstart-minimal.json --quiet

# 2) 抓出坏料号（R1 料号 C176465 → C9999999）：FAIL 116/117，退出码 2
python -m revguard check --baseline examples/demo/quick-baseline.json --candidate examples/demo/quick-bad-supplier.snapshot.json --contract examples/demo/quickstart-minimal.json --quiet

# 3) 导入变更后的评审豁免档：PASS 119/119，退出码 0
python -m revguard check --baseline examples/demo/quick-baseline.json --candidate examples/demo/quick-fixed.snapshot.json --contract examples/demo/quickstart-import-accepted.json --quiet
```

同一候选 `quick-fixed.snapshot.json` 换合同得三种结论：minimal → FAIL 116/117（新增 PCB DRC 违规 9 条）；strict → FAIL 117/119（新增 9 条 + 总数 11 超上限 0）；accepted → PASS 119/119（豁免 `safeClearance`/`Common`，PCB DRC 总数上限 11）。看差异用：

```powershell
python -m revguard diff --baseline examples/demo/quick-baseline.json --candidate examples/demo/quick-fixed.snapshot.json
```

真实 EDA 端到端测试（会无界面打开示例工程副本，需已安装 lceda-pro）：

```powershell
$env:REVGUARD_E2E = '1'
python -m unittest discover -s tests -p "test_e2e_eda.py" -v
```

## 7. 安全与排障

- **原工程安全**：`snapshot` 把工程（文件或目录）复制到系统临时目录（`revguard-*`），用 `lceda-pro open --headless true` 打开副本，`invoke` 执行提取脚本，随后 `session close --session <id> --destroy` 并删除临时目录；原工程只读。不要对用户工程直接做任何修改。
- **`--session`**：复用已有 lceda-pro 会话时**不复制工程、也不关闭该会话**，只向该会话 `invoke` 提取脚本，读的是该会话当前打开的工程——必须确认它就是待快照的工程（`<工程>` 位置参数仍需给出）。
- **不要调用 `lceda-pro stop`**：它会停掉共享 server，影响用户其他会话；RevGuard 只用 `session close --session <id> --destroy` 关闭自己打开的会话。
- **js 脚本纯 ASCII**：`revguard/js/` 下由 EDA 执行的脚本（`extract.js` 等）必须保持纯 ASCII——lceda-pro 可能按 ANSI 解码脚本，中文会乱码/语法错；参数走 JSON（`ensure_ascii=True`）。修改脚本时不要引入非 ASCII 字符。
- **快照慢**：约 30–120 秒，给足超时（CLI `--timeout` 默认 240 秒；MCP `timeout` 10–1800 秒）。
- **找不到 lceda-pro**：先 `python -m revguard doctor`；报 `lceda-pro CLI 未找到` 时设 `LCEDA_PRO_EXE` 或用全局 `--exe`（写在子命令之前）。
- **Windows 中文乱码**：`$env:PYTHONIOENCODING='utf-8'`（或 `python -X utf8 -m revguard ...`）；JSON/报告以 UTF-8 写出。
- **退出码 1 的常见原因**：文件不存在（`[revguard] 文件不存在: ...`）、合同 JSON 非法（`[revguard] 输入错误: ...`）、lceda-pro 调用失败/超时（`[revguard] lceda-pro 错误: ...`）；退出码 2 若以 `usage:` 开头则是参数写错，修正命令即可。
- **真实 EDA 端到端测试**默认跳过，必须设 `REVGUARD_E2E=1` 才会执行。
- 本工具只基于快照对比与合同判定，不替代人工电气评审与实测；PASS 也不代表设计正确。

---
*RevGuard 改板守门员 · 只做验证与报告，不改板。*
