# RevGuard 改板验证报告

- 结论：❌ **FAIL**（拦截：候选板存在未授权改动或回归）
- 合同：`quickstart-import-strict` — 快速入门工程：同步 PCB 与原理图（导入变更，严格档：要求 PCB DRC 清零）
- 基线：quickstart（快照 2026-12-25T00:17:39+08:00，33 器件 / 16 网络）
- 候选：quick-fixed-1798129207（快照 2026-12-25T00:20:59+08:00，33 器件 / 16 网络）
- 检查项：119 项，通过 117，未通过 2

## 一、未通过项

| 检查项 | 说明 |
|---|---|
| 不引入新的 PCB DRC 违规 | 新增 PCB DRC 违规 9 条，超过上限 0：[safeClearance/Safe Spacing] safeClearance; [safeClearance/Safe Spacing] safeClearance; [safeClearance/Safe Spacing] safeClearance |
| PCB DRC 违规总数 ≤ 0 | 候选 PCB DRC 违规总数 11（上限 0） |

## 二、通过项

- ✔ 网络 $1N10436：基线 5 引脚 保持不变
- ✔ 网络 $1N10660：基线 3 引脚 保持不变
- ✔ 网络 $1N13327：基线 2 引脚 保持不变
- ✔ 网络 $1N13796：基线 3 引脚 保持不变
- ✔ 网络 $1N14821：基线 5 引脚 保持不变
- ✔ 网络 $1N15445：基线 4 引脚 保持不变
- ✔ 网络 $1N15475：基线 3 引脚 保持不变
- ✔ 网络 $1N15740：基线 3 引脚 保持不变
- ✔ 网络 $1N22192：基线 5 引脚 保持不变
- ✔ 网络 $1N6954：基线 2 引脚 保持不变
- ✔ 网络 $1N9962：基线 2 引脚 保持不变
- ✔ 网络 GND：基线 20 引脚 保持不变
- ✔ 网络 VCC：基线 7 引脚 保持不变
- ✔ 网络 VCC_IN：基线 6 引脚 保持不变
- ✔ 网络 VO1：基线 5 引脚 保持不变
- ✔ 网络 VO2：基线 4 引脚 保持不变
- ✔ 器件 C1 存在（CD1H473KC9BER1E000）
- ✔ 器件 C2 存在（CT4-0805B103K500F1）
- ✔ 器件 C3 存在（DCS104M26Y5UF6FJ5A0）
- ✔ 器件 C4 存在（DCS104M26Y5UF6FJ5A0）
- ✔ 器件 C5 存在（RF063M101LO8*16TA-1A1E）
- ✔ 器件 C6 存在（LW100M2501017PV4）
- ✔ 器件 C7 存在（DCS104M26Y5UF6FJ5A0）
- ✔ 器件 C8 存在（LW100M2501017PV4）
- ✔ 器件 D1 存在（1N4148TR）
- ✔ 器件 D2 存在（1N4148TR）
- ✔ 器件 D3 存在（1N4148TR）
- ✔ 器件 DC1 存在（DC005-T20）
- ✔ 器件 LED1 存在（204-10SDRD/S530-A3-L）
- ✔ 器件 P1 存在（2.54-1*2P母）
- ✔ 器件 P2 存在（2.54-1*2P母）
- ✔ 器件 P3 存在（2.54-1*2P母）
- ✔ 器件 P4 存在（2.54-1*2P母）
- ✔ 器件 P5 存在（2.54-1*2P母）
- ✔ 器件 P6 存在（2.54-1*2P母）
- ✔ 器件 R1 存在（MFR-25JT-52-1K）
- ✔ 器件 R10 存在（3296W-1-101LF）
- ✔ 器件 R11 存在（MF1/4W-8.2KΩ±1%T52_1）
- ✔ 器件 R2 存在（MFR0W4F2002A50）
- ✔ 器件 R3 存在（MFR0W4F1003A50）
- ✔ 器件 R4 存在（MFR-25FTE52-47K）
- ✔ 器件 R5 存在（3296W-1-103）
- ✔ 器件 R6 存在（MFR-25FTE52-47K）
- ✔ 器件 R7 存在（MF1/4W ±1% 16K STB5）
- ✔ 器件 R8 存在（3296W-1-103）
- ✔ 器件 R9 存在（MFR-25JT-52-1K）
- ✔ 器件 U1 存在（DB301V-5.0-2P-BU-P）
- ✔ 器件 U3 存在（TL072CP）
- ✔ 器件 U4 存在（NE555DR）
- ✔ 器件 C1 封装保持 CAP-TH_L6.5-W3.0-P5.00-D0.6
- ✔ 器件 C2 封装保持 CAP-TH_L6.5-W3.0-P5.00-D0.6
- ✔ 器件 C3 封装保持 CAP-TH_L6.5-W3.0-P5.00-D0.6
- ✔ 器件 C4 封装保持 CAP-TH_L6.5-W3.0-P5.00-D0.6
- ✔ 器件 C5 封装保持 CAP-TH_BD5.0-P2.00-D0.5-FD
- ✔ 器件 C6 封装保持 CAP-TH_BD5.0-P2.00-D0.5-FD
- ✔ 器件 C7 封装保持 CAP-TH_L6.5-W3.0-P5.00-D0.6
- ✔ 器件 C8 封装保持 CAP-TH_BD5.0-P2.00-D0.5-FD
- ✔ 器件 D1 封装保持 DO-35_BD2.0-L4.2-P8.20-D0.5-RD
- ✔ 器件 D2 封装保持 DO-35_BD2.0-L4.2-P8.20-D0.5-RD
- ✔ 器件 D3 封装保持 DO-35_BD2.0-L4.2-P8.20-D0.5-RD
- …其余 57 项通过（详见 JSON 结果）

## 三、改动差异（原理图网表）

无任何网表 / 器件改动（候选与基线一致或仅物理层变化）。

## 四、PCB 与原理图网表一致性

- 基线：不一致；候选：一致

## 五、DRC 对比

- PCB DRC：failed/1 → failed/11；新增 9 条，修复 1 条
  - 新增：[safeClearance/Safe Spacing] safeClearance
  - 新增：[safeClearance/Safe Spacing] safeClearance
  - 新增：[safeClearance/Safe Spacing] safeClearance
  - 新增：[safeClearance/Safe Spacing] safeClearance
  - 新增：[safeClearance/Safe Spacing] safeClearance
  - 新增：[Common/No Connection] Common
  - 新增：[Common/No Connection] Common
  - 新增：[Common/No Connection] Common
  - 修复：[Import Changes/Netlist Error] PCB and schematic netlist does not match. You can click on the rule name "Import Changes" to view the difference.
- 原理图 DRC：error 0 → 0，warn 1 → 1；新增 0 条，消失 0 条

---
*本报告由 RevGuard 改板守门员生成；判定只基于快照对比与合同，不替代人工电气评审与实测。*
