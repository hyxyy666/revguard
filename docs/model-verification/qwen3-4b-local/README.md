# Qwen3-4B 本地 llama.cpp 验证记录（第二家厂商）

> 参赛话题：**#嘉立创EDA AI生态热身赛**

本目录记录 RevGuard 改板守门员在 **AI Agent 赛道** 下对第二家模型厂商 **Qwen** 的本地验证：模型在本机 `llama.cpp` 服务上运行，通过 `agent_runner.py`（OpenAI 兼容接口 + 受限 CLI 工具）读取 `skills/revguard/SKILL.md`，自行组织并执行 `python -m revguard ...` 命令，核对退出码与关键数字。

## 1. 环境与模型

| 项 | 记录 |
|---|---|
| 模型厂商 | **Qwen**（阿里巴巴 / 通义千问） |
| 模型名称 | **Qwen3-4B**（GGUF 量化 `Q4_K_M`，4.02B 参数） |
| 模型文件 | `Qwen/Qwen3-4B-GGUF` → `Qwen3-4B-Q4_K_M.gguf` |
| 模型文件校验 | 大小 2,497,280,256 字节；SHA256 `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5` |
| 模型来源 | ModelScope：`https://modelscope.cn/models/Qwen/Qwen3-4B-GGUF/resolve/master/Qwen3-4B-Q4_K_M.gguf`（也见 hf-mirror：`Qwen/Qwen3-4B-GGUF`） |
| 推理运行时 | **llama.cpp b9637 (aedb2a5e9)**，Windows x64 Vulkan 版；分发包 `llama-b9637-bin-win-vulkan-x64.zip`（38,556,528 字节，hf-mirror 镜像仓 `limnmn/llama.cpp-b9637-Windows-Runtime`） |
| 硬件 | AMD Ryzen 7 7745HX（8 核 16 线程）；NVIDIA GeForce RTX 4070 Laptop GPU 8 GB（Vulkan0 设备，`-ngl 99` 全层卸载） |
| 系统 / Python | Windows 11 x64；Python 3.12.4；RevGuard 0.1.0（`python -m revguard version` → `revguard 0.1.0`） |
| EDA 环境 | 嘉立创EDA专业版 `JLCEDA Pro 4.1.140.8cc86230`，`lceda-pro` CLI：`D:\lceda-pro\lceda-pro.exe`（`doctor` → `ok: true`，退出码 0） |
| 验证日期 | 2026-12-25 20:51（UTC+8） |
| 验证范围 | 离线快照样例（仓库内预采集快照 + 预置合同），不依赖嘉立创EDA 即可复验 |

## 2. 复现步骤

### 2.1 启动模型服务

```powershell
# 运行时分发版解压目录（含 llama-server.exe 与 ggml-vulkan.dll 等 DLL）
$llama = 'E:\DeepSeekHarnessData\workspace\qwen-run\llama\vulkan'
$env:Path = "$llama;$env:Path"

& "$llama\llama-server.exe" `
  -m 'E:\DeepSeekHarnessData\workspace\qwen-run\models\Qwen3-4B-Q4_K_M.gguf' `
  -c 16384 -ctk q8_0 -ctv q8_0 -ngl 99 -t 8 `
  --host 127.0.0.1 --port 8080 --jinja
```

- `-ngl 99` 将层卸载到 Vulkan0（RTX 4070 Laptop）。日志确认：`Vulkan0 : NVIDIA GeForce RTX 4070 Laptop GPU (7948 MiB, 7180 MiB free)`、`model loaded`、`server is listening on http://127.0.0.1:8080`。
- 健康检查：`Invoke-WebRequest http://127.0.0.1:8080/health` → `{"status":"ok"}`；`/v1/models` 返回 `Qwen3-4B-Q4_K_M.gguf`。

### 2.2 运行 Agent 验证脚本

```powershell
# agent_runner.py 顶部的 REPO / PY 为作者机器路径，换机器时按实际路径修改
$py = 'C:\Program Files\Python312\python.exe'
& $py -X utf8 .\agent_runner.py http://127.0.0.1:8080 'E:\DeepSeekHarnessData\workspace\qwen-run\artifacts-gpu' 16 qwen3
```

`agent_runner.py` 要点（纯标准库）：

- System prompt = 角色说明 + 仓库的 `skills/revguard/SKILL.md`（11,903 字符），并注入用户任务（`version`、`doctor`、两个 `check`、一个 `diff`）。
- 只提供唯一工具 `run_command`；白名单正则仅允许 `python -m revguard (version|doctor|check|diff|snapshot|init-contract)`，按空白拆分参数后用 `subprocess.run` 逐参数执行（不经 shell），`cwd=revguard` 仓库根，单命令超时 90 秒，返回 `stdout / stderr / exit_code`。
- 请求参数：`temperature=0.2`、`max_tokens=900`、`tools=[run_command]`、`tool_choice=auto`、`chat_template_kwargs={"enable_thinking": False}`；最多 16 轮；每个请求超时 600 秒。
- 输出：本目录的 `transcript.txt`（完整对话与工具输出）与 `run-log.json`（逐轮结构化日志，含 `tool_calls`、`elapsed`、`final`）。

## 3. 实际结果（一次完整运行）

本次运行（Vulkan GPU）耗时 **50.5 秒**，**3 轮对话、5 次工具调用**，模型自行调用工具并逐项汇报：

| # | 模型调用 | 退出码 | 实际结果要点 | 与预期 |
|---|---|---|---|---|
| 1 | `python -m revguard version` | 0 | `revguard 0.1.0` | ✅ |
| 2 | `python -m revguard doctor` | 0 | `ok: true`；`cli: D:\lceda-pro\lceda-pro.exe`；`version: JLCEDA Pro 4.1.140.8cc86230` | ✅ |
| 3 | `check`（坏料号：baseline vs quick-bad-supplier，合同 quickstart-minimal） | **2** | **FAIL**；117 项 / 通过 116 / 未通过 1；唯一未通过项「保留料号 R1」：期望 `C176465`，实际 `C9999999` | ✅ 一致 |
| 4 | `check`（评审豁免：baseline vs quick-fixed，合同 quickstart-import-accepted） | **0** | **PASS**；119 项全部通过 | ✅ 一致 |
| 5 | `diff`（baseline vs quick-fixed） | 0 | 网表差异（无）、器件差异（无）；PCB DRC `failed/1 → failed/11`（新增 9，修复 1）；原理图 DRC `error 0 → 0, warn 1 → 1`（新增 0，消失 0）；一致性 `不一致 → 一致` | ✅ 一致 |

模型在第 3 轮给出的最终总结中正确复述了：version 0.1.0、doctor 成功且版本为 `JLCEDA Pro 4.1.140.8cc86230`、样例一 FAIL（exit 2）116/117 唯一未过项 R1 料号期望 C176465 实际 C9999999、样例二 PASS（exit 0）119/119、样例三 PCB DRC 1→11 新增 9 修复 1、原理图 warn 1→1、一致性 不一致→一致，并逐项判断与预期一致（原文见 `transcript.txt` 末尾）。

### 如实备注

- 模型在最终总结里把样例三（`diff`）也写作「PASS（退出码 0）」——`diff` 是信息性差异报告（退出码 0 表示成功完成，不是门禁 PASS/FAIL 判定）；其引用的全部数字与预期一致。本记录按实际结果列表明示。
- 在此之前先用 CPU 版运行时（`llama-b9637-bin-win-cpu-x64.zip`，`-t 12`、不卸载 GPU）跑过一轮：前 2 轮已正确完成同样的 5 条命令（version / doctor / 两个 check / diff，退出码 2、0、0 均正确），但第 3 轮最终总结请求因 CPU 推理太慢（约 5 token/s，加上长上下文 prompt 处理）撞到 600 秒单请求超时而中断；那一轮不计为完整通过，切到 Vulkan GPU 后重跑得到上面的完整结果。
- 两轮使用的输入样例、合同、Skill 与命令完全一致；`agent_runner.py` 的修复（去掉重复的 `-m` 前缀）只是在工具执行器侧，不改变模型可见的任务或预期。

## 4. 产物清单

| 文件 | 说明 |
|---|---|
| `README.md` | 本记录（环境、复现步骤、结果、备注） |
| `agent_runner.py` | 实际使用的本地 Agent 循环（OpenAI 兼容 + 受限 `run_command` 工具） |
| `transcript.txt` | 完整运行记录：3 轮对话、5 次工具调用与全部 stdout/stderr/退出码 |
| `run-log.json` | 逐轮结构化日志（tool_calls、elapsed、final） |
| `bad-supplier.check.json` / `bad-supplier.report.md` | 样例一机器可读结果与 Markdown 报告（FAIL 116/117，exit 2） |
| `accepted.check.json` / `accepted.report.md` | 样例二机器可读结果与 Markdown 报告（PASS 119/119，exit 0） |
| `diff.json` | 样例三差异 JSON 结果 |

—— 记录完 ——
