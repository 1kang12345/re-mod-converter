<div align="center">

# RE Mod Converter

**通用 3D 角色模型 → 《生化危机 6》/《生化危机 4：重制版》可安装 MOD 的转换工具链**

*A model-agnostic PMX → Resident Evil 6 / Resident Evil 4 Remake character-replacement mod toolkit*

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#环境与安装)
[![Node.js 18+](https://img.shields.io/badge/Node.js-18%2B-339933?logo=node.js&logoColor=white)](#环境与安装)
[![Tests](https://img.shields.io/badge/Tests-72%20Python%20%2B%209%20Node-brightgreen)](#测试与验证)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D6)](#环境与安装)

</div>

---

## 目录

- [项目简介](#项目简介)
- [核心优势](#核心优势)
- [效果展示](#效果展示)
- [功能总览](#功能总览)
- [系统架构](#系统架构)
- [环境与安装](#环境与安装)
- [使用教程](#使用教程)
  - [RE4R 转换教程](#re4r-转换教程)
  - [RE6 转换教程](#re6-转换教程)
  - [安装与部署](#安装与部署)
  - [续跑与回读](#续跑与回读)
  - [命令行参数参考](#命令行参数参考)
- [能力边界与适用范围](#能力边界与适用范围)
- [测试与验证](#测试与验证)
- [文档与样例](#文档与样例)
- [常见问题](#常见问题)
- [许可证与声明](#许可证与声明)

---

## 项目简介

**RE Mod Converter** 把「任意 PMX 角色模型 → 可安装的生化危机角色替换 MOD」这件事，从一次性的手写脚本沉淀为一条**模型无关、可复现、全链路可验证**的工程流水线。

它同时覆盖两套完全不同的引擎与包格式：

| 游戏 | 引擎 / 管理器 | 工具链产出 |
|---|---|---|
| **《生化危机 4：重制版》（RE4R）** | RE Engine + Fluffy Mod Manager | `.mesh.221108797`（body / face / hair）、基础 + `LIL_TOON` 两套 `.mdf2.32`、BC7 `.tex.143221013`、全自动 `.chain.53` 物理链、可选 `Cutscene Guard` 过场保护 addon、Fluffy 标准候选 ZIP |
| **《生化危机 6》（RE6 / PC DX9）** | MT Framework | 按目标真实骨架动态绑定的 `.mod`、可选独立 17 骨手部、4096² BC1 动态图集与中性法线、ARC 白名单重打包候选 ZIP、带备份/校验/回滚的部署器 |

配套的 **`re6-mod-assistant`** 是只读的体检、规划与校验助手：深度解析 PMX、生成 X→Y 骨骼语义映射与方案、登记本地母版、扫描案例库、离线校验候选包与 Fluffy `installed.ini` 冲突，提供 CLI 与 MCP stdio 两种接入方式（Node.js，零第三方依赖）。

> **这不是「某个角色的转换脚本」。** `examples/` 下的 Warfarin 工程只是回归基准与样例；通用代码不写死任何模型、材质名、骨序号或身高表。

| 维度 | 说明 |
|---|---|
| 输入 | 任意 PMX 2.0/2.1 模型（含贴图）+ 同槽位母版参考包 |
| 输出 | 离线候选 MOD ZIP + `reports/pipeline.json` 全量审计 + Blender 回读预览图 |
| 角色槽位 | RE4R 7 角色（`cha0..cha6`）；RE6 8 角色（`uPl00..07`） |
| 入口 | `python convert.py`；`node re6-mod-assistant/cli.mjs` / `mcp-server.mjs`；`python -m toolkit.re6.deploy` |

---

## 核心优势

1. **模型无关的体型自适应绑定引擎**
   `toolkit/common/adaptive_rig.py` 通过多语言语义骨名（中文 / 日文 / 英文 MMD 习惯命名）实时测量任意 PMX 的关节坐标与比例，不依赖固定骨序号、身高表或材质名。自动识别 A/T-pose 与手臂下垂角度，提供 `fit_target`（对齐目标关节，防动作穿模）与 `preserve_proportion`（保留源体型比例）两种策略；30 根手指指骨 1:1 对齐目标指关节枢轴；头部采用独立等比刚体放置（永不拉伸变尖），并以 `--head-scale auto` 按实测脸部高度/身高比自动把 Q 版大头收敛到写实头身比（阈值 0.140，映射区间 0.80–1.00，写实 8 头身保持 1.00）；肩部松弛只作用于纯脊柱披风布料，不会在三角肌上顶出尖角。

2. **RE4R 原生格式全链路，一键产出即可交付 Fluffy**
   从 `.mesh` / `.mdf2` / `.tex` / `.chain.53` 到 Fluffy 组件全部由本仓库生成：纯 Python 的 `.chain.53` 解析/写出器（112B header、176B setting、16B 对齐、MMH3-32 wide hash，真实样本字节级 round-trip 校验）；自动从 PMX 带权非人形子骨树提取头发 / 裙摆 / 披风 / 饰品物理链，追加零权重 `*_End` 骨并写入内嵌骨架；主包 + `LILTOON` addon + 可选 `Cutscene Guard` addon 三合一打包。

3. **从专业 MOD 逆向沉淀的确定性规则，而非玄学调参**
   闭式 44 根零权重保护骨（`t_G = (p_C − p_P) · R_P⁻¹ − t_C_native`，子骨局部平移还原为原版值）；从转换后网格实测 8 点鞋底探针 + 整段过场锁定抬升的两相位 Lua；统一 `LIL_TOON` 色板（暖粉防脏阴影三件套、脸/身两态 `RimColor`、MatCap / Backlight / Specular / Reflection / Metallic 全零抗塑料锁）；经真实生产包验证的头发 / 裙摆 / 披风 / 饰品物理预设与碰撞笼。

4. **在真实高复杂度模型上完成端到端压力验证**
   29.8 万顶点 / 660 骨 / 53.3° 大角度 A-pose 的模型可一次跑通（超大材质自动空间分块、物理骨 `uint8` 预算控制与过深链抽稀、跨网格物理链路由）；44 个材质共用 7 张源图的模型自动去重，包体由 149.1 MB 降至 42.5 MB；实机问题（硬质帽子被当软体链、脸颈权重误染下巴、肩部尖角）均已沉淀为通用修复并附回归测试；贴图前缀截断至 16 字符，规避 Windows 260 字符路径上限。

5. **RE6 跨角色通用路线**
   支持全部 8 个可替换角色；母版既可是已验收 MOD ZIP，也可是原版游戏 ARC 目录（`--master-dir` 直转）。按 `(boneCount, fn_ids, active_material, hand_mode)` 自动发现并分组目标骨架；三档手指路由（`body_fingers` / `separate_17bone_hands` / `wrist_fold`）；辅助骨有则分权、无则安全折叠；MaxRects 4096×4096 DXT1 图集（12 px gutter、保色相高光压限 232）、中性 BC3 法线；ARC 白名单差分审计。

6. **只读优先、全链路可验证、对自动化友好**
   助手层全程只读；转换只写 `<out>`；RE4R 部署交给 Fluffy，工具不碰游戏目录；RE6 `deploy` 具备进程检测、首次备份、逐文件哈希校验、失败回滚与精确恢复。每个阶段都落盘机器可读的 JSON 报告，并支持 Blender + RE Mesh Editor 回读、UV 回归断言、贴图解码往返、物理链独立审计与 Cycles 多机位预览；同一套 CLI 加 MCP stdio，便于接入 AI Agent 工作流。

---

## 效果展示

> 下图为通用管线产出的候选包在 Blender 回读渲染与游戏实机中的实际画面（实机截图来自作者本地测试）。角色与游戏版权归原权利人所有；更多高清图、来源说明与 B 站视频分镜建议见 [`docs/showcase/README.md`](docs/showcase/README.md)。

<a href="docs/showcase/promo_fullchain.jpg"><img src="docs/showcase/promo_fullchain.jpg" alt="从原始 MMD 模型到 RE6 / RE4R 转换成品与 RE6 实机画面" width="100%"></a>

<table>
<tr>
<td width="33%" align="center"><a href="docs/showcase/re4r_specter_ingame_ashley.jpg"><img src="docs/showcase/re4r_specter_ingame_ashley.jpg" alt="RE4R 归溟幽灵鲨实机画面" width="100%"></a><br><b>RE4R · 归溟幽灵鲨</b><br><sub>88,842 顶点 / 523 骨 / 35 条自动物理链</sub></td>
<td width="33%" align="center"><a href="docs/showcase/re4r_claude_ingame.jpg"><img src="docs/showcase/re4r_claude_ingame.jpg" alt="RE4R Claude 大小姐实机画面" width="100%"></a><br><b>RE4R · Claude 大小姐</b><br><sub>75,474 顶点 / 849 骨 / 103,317 三角</sub></td>
<td width="33%" align="center"><a href="docs/showcase/re4r_surtr_ingame_run.jpg"><img src="docs/showcase/re4r_surtr_ingame_run.jpg" alt="RE4R 史尔特尔 缤纷奇境实机画面" width="100%"></a><br><b>RE4R · 史尔特尔：缤纷奇境</b><br><sub>298,418 顶点 / 660 骨 / 53.3° A-pose</sub></td>
</tr>
</table>

- **全流程对照**：[`promo_fullchain.jpg`](docs/showcase/promo_fullchain.jpg) 展示同一份 Warfarin PMX 从原始 MMD 模型 → RE6 成品渲染 → RE6 实机 → RE4R 成品渲染的完整链路；单图对照见 [`docs/showcase/README.md`](docs/showcase/README.md)。
- **角色合集**：[`promo_re4r_cast.jpg`](docs/showcase/promo_re4r_cast.jpg) 汇总 3 个不同骨架与体型的 RE4R 实机角色；[`promo_title.jpg`](docs/showcase/promo_title.jpg)（视频封面 / 标题页）与 [`promo_pipeline.jpg`](docs/showcase/promo_pipeline.jpg)（流水线技术总览）可直接用于视频或分享图。

---

## 功能总览

### 转换生产线能力矩阵

| 能力 | RE4R（`--game re4r`） | RE6（`--game re6`） |
|---|---|---|
| 目标槽位 | `cha0..cha6`：里昂 / 阿什莉 / 路易斯 / 艾达 / 克劳萨 / 汉克 / 威斯克 | `uPl00..07`：里昂 / 海伦娜 / 克里斯 / 皮尔斯 / 杰克 / 雪莉 / 艾达 / 特工 |
| 母版基准 | 同槽位 Fluffy 包（主包 + `LIL_TOON` addon） | 已验收 MOD ZIP，或原版 DX9 ARC 目录（`--master-dir`） |
| 网格输出 | 三网格 `cha000_00/10/20.mesh.221108797`（body / face / hair），内嵌骨架 + 权重 + UV + 切线 | 按骨架签名分组的 `.mod` + 可选 17 骨独立手部 `.mod` |
| 材质输出 | 基础 PBR + `LIL_TOON` 两套 `.mdf2.32`；重写 `BaseDielectricMap` 贴图槽并注入 LIL 不变量 | 重写 MRL 材质库记录并回写原版常量块 |
| 贴图输出 | BC7 sRGB `.tex.143221013`；共享源图自动去重、透明策略、自动跳过零 alpha 隐藏材质、重合换脸层与透明表情贴片 | 动态 4096² BC1 图集 + 中性平法线 BC3；高光保色相压限 |
| 物理 | `--physics auto` 从 PMX 自动提取头发 / 裙摆 / 披风 / 饰品链，生成 `.chain.53`（预设 + 身高缩放碰撞笼 + 防撕裂 Link） | 沿用原版 / 母版 |
| 过场增强 | 可选 44 根闭式保护骨（`--guard-bones auto`）+ 可选 `Cutscene Guard` addon（`Cutscene_Neck.lua` / `Cutscene_Feet.lua`） | — |
| 质量门禁 | 主脸 UV 回归、权重 / 未加权统计、贴图往返、物理链独立解析审计、Blender 回读 + Cycles 预览、ZIP 终审、`re6-mod-assistant verify` | ARC 条目白名单 diff、`.mod` 重解析回读、`7z t`、`re6-mod-assistant verify` |
| 部署 | 由 Fluffy Mod Manager 安装（工具不写游戏目录） | `python -m toolkit.re6.deploy <zip> status / install / restore` |

### `re6-mod-assistant` 七个动作

| 动作 | 用途 | 磁盘写副作用 |
|---|---|---|
| `inspect` | 只读深度体检 PMX（姿态、包围盒、权重分布、每材质双面 65,535 顶点预警、半透明/描边材质、缺失贴图、X→Y 骨骼预映射与未知加权骨）或 RE6 语音 WAV | 无 |
| `plan` | 基于真实体检结果与动态母版生成定制方案 Markdown；`--write-preset` 导出骨名映射 JSON（`--dry-run` 仅预览） | 写 `plans/`（dry-run 无） |
| `verify` | 离线校验候选包（`.zip` / `.rar` / `.7z` / 目录）：结构、槽位、重复条目、`modinfo.ini` / `addonfor`、母版文件 diff、RE4R Fluffy `installed.ini` 互斥冲突 | 无 |
| `register_master` | 登记本地已验收母版到 `masters.json`（自动 SHA-256 与文件统计） | 写 `masters.json` |
| `masters` | 列出可用游戏 Profile 与已登记母版 | 无 |
| `knowledge` | 输出指定游戏的客观规格、可选路线与本地样例总览 | 写 `knowledge/` |
| `scan` | 宽容扫描案例目录（单包、`.zip/.rar/.7z`、跳过聚合包、关联验收证据，按指纹缓存） | 写 `cache/` |

- 内置 `re6` / `re4r` 两个 Profile；在 `<dataDir>/profiles/*.json` 放入 JSON 即可扩展新游戏，无需改核心代码。
- MCP stdio server：`node re6-mod-assistant/mcp-server.mjs`，暴露 `mod_assistant` 及兼容别名 `re6_mod`，返回文本 + `structuredContent`。

---

## 系统架构

### 分层设计

```text
┌──────────────────────────────────────────────────────────────────────┐
│ 入口层                                                                │
│   convert.py（统一 CLI）   re6-mod-assistant/cli.mjs   MCP stdio      │
├──────────────────────────────────────────────────────────────────────┤
│ 规划层（只读）  re6-mod-assistant/                                    │
│   pmx.js · bone-mapper.js · planner.js · verifier.js · registry.js    │
│   scanner.js · profiles/{re6,re4r,index}.js · archive/zip/wav         │
├──────────────────────────────────────────────────────────────────────┤
│ 通用转换引擎  toolkit/common/                                         │
│   source.py（SourceData + 语义角色解析）                              │
│   adaptive_rig.py（TargetRig / AdaptiveRig / classify_parts）         │
│   io_utils.py（外部工具路径、Blender 调用、哈希、JSON IO）            │
├──────────────────────────────────┬───────────────────────────────────┤
│ RE4R 后端  toolkit/re4r/          │ RE6 后端  toolkit/re6/            │
│   prepare.py → bl_write_meshes    │   master.py（目标发现 / 母版）    │
│   → bl_convert_textures           │   bind.py（动态骨架绑定）         │
│   → bl_build_mdfs → chain_gen     │   atlas.py（MaxRects 图集/BC1）   │
│   → guard_bones / cutscene_guard  │   package.py（ARC 打包 / MRL）    │
│   → package.py → render_readback  │   readback.py / deploy.py         │
├──────────────────────────────────┴───────────────────────────────────┤
│ 外部工具（不随仓库分发）                                               │
│   Blender 4.3 · MMD Tools · RE Mesh Editor · Modding Toolkit          │
│   RE6 Model Editor · Code X GUI · FluffyQuack ARCtool · 7-Zip         │
└──────────────────────────────────────────────────────────────────────┘
```

### RE4R 数据流

1. **源数据导出**：`toolkit/re6/source_export.py`（Blender + MMD Tools）把 PMX 导出为 `work/export/source.npz`（坐标 `[x, y, -z]`、面绕序按顶点法线修正、每顶点最多 4 骨归一化权重）与 `source.json`（模型名 / 材质 / 贴图 / 骨骼）。
2. **语义骨映射**：`re6-mod-assistant plan --write-preset` 生成 `reports/preset.json`（`directMap` / `foldToAncestorMap` / `unresolved`）；`SourceData.resolve_roles()` 在父级回退后仍存在未解析加权骨时直接报错。
3. **母版模板提取**：解压母版 ZIP → `bl_extract.py` 通过 RE Mesh Editor 读取 body / face / hair 的模板骨架关节、脸部中心与 MDF 材质表 → `work/template_info.json`，并按目标角色与母版槽位目录解析 `chaN`。
4. **部件分类与体型自适应绑定**：`classify_parts()` 按顶点权重优先把材质分为 body / face / hair、手部材质、半透明与自动跳过项；`AdaptiveRig.transform()` 完成 A/T-pose 抬平、分段肢体对齐、30 指骨对齐、头部刚体放置与头身比归一化，输出 `RigResult`。
5. **RE4R 预处理**（`prepare_re4r()`）：
   - 源骨权重映射到模板骨，top-4 归一化；
   - 贴图策略与去重（共享源图 + 同策略 + 同底色合并为一份）；
   - 自动提取物理链（头发按实骨数选 `hair_short/mid/long`，裙摆 `skirt`、披风 `cape`、其余 `ornament`），受 `uint8` 预算约束（≤255 加权骨 / ≤255 chain group）；超预算时先均匀抽稀过深链（避免裙摆相邻片一半动一半冻结），仍超才按质量裁剪，并按顶点加权归属路由到 body / hair 网格；写出 `.chain.53` 与内嵌物理骨；
   - 44 根保护骨计划（`auto` 仅在母版 body 骨架含 `*_end` 保护骨时注入，避免与母版 `cha000.skeleton.5` 层级错位）；
   - 实测 8 点鞋底探针（每侧 2 Foot + 2 Toe，过滤混入的高处布料异常点）；
   - 主脸材质选择（按几何特征，不依赖材质命名）、脸部椭球法线 + 颈部圆柱法线平滑、眼骨跟随与自然颈弯权重；
   - 主脸材质 UV 回归断言（暗色五官不得被翻到头顶）。
6. **Blender 写出**：
   - `bl_write_meshes.py` → `.mesh.221108797`（附加物理骨、可选保护骨，写入文件级 UV 约定并断言）；
   - `bl_convert_textures.py` → PNG → BC7 DDS（Modding Toolkit `texconv_native`）→ `.tex.143221013`（RE Mesh Editor `DDSToTex`）→ 回读校验宽高 / 版本 / 格式；
   - `bl_build_mdfs.py` → 基础 PBR 与 `LIL_TOON` 两套 `.mdf2.32`，注入暖粉阴影 / 两态 `RimColor` / 抗塑料锁，断言不含母版角色残留路径。
7. **Fluffy 组装**（`stage_package()`）：主包 + `(LILTOON)` addon（`addonfor=<主包名>`）+ 可选 `(Cutscene Guard)` addon；校验母版角色名残留与未解析贴图引用均为 0。
8. **回读与渲染**（`render_readback.py`）：在 `work/installed_sim` 中按 Fluffy 顺序叠加主包与 addon → RE Mesh Editor 回读 → 权重 / UV / 贴图解码往返 / 物理骨检查 → Cycles 渲染默认 6 机位（`front` / `back` / `three_quarter` / `face_detail` / `pose_fingers` / `hand_fingers_detail`）→ `readback/readback_report.json`。
9. **打包与终审**（`zip_package()` + `audit_zip()` + `verify_package()`）：ZIP 完整性、顶层组件结构、链文件解析摘要、母版残留、可选 `installed.ini` 冲突审计 → `dist/<name>.zip` 与 `reports/pipeline.json`（含 SHA-256）。

### RE6 数据流

1. `source_export.py` 导出源模型 → 2. `re6-mod-assistant plan` 生成骨名映射预设 → 3. `master.py` 提取目标 ARC 并按 `(boneCount, fn_ids, active_mat, hand_mode)` 分组发现活跃材质、手部模板与支撑组件 → 4. 每组用目标真实 `.mod` 骨架构造 `TargetRig` 并执行 `AdaptiveRig` → 5. `atlas.py` 为每种手部路由模式构建 4096² BC1 图集与中性法线 → 6. `bind.py` 写入主体 `.mod`（含辅助骨分权 / 折叠与三档手指路由）及可选 17 骨独立手部 → 7. `package.py` 按 ARC 白名单计划改写并 `ARCtool` 重打包、回写 MRL 常量块 → 8. `readback.py` 解包 ARC、做条目差分与 `.mod` 重解析回读、`7z t`、助手 `verify` → `reports/pipeline.json`。

### 仓库结构

```text
re-mod-converter/
├─ convert.py                      # 统一转换 CLI（RE6 / RE4R）
├─ re6-mod-assistant/              # 只读体检 / 规划 / 骨骼映射 / 离线校验（Node.js ≥18，零依赖）
│  ├─ cli.mjs / mcp-server.mjs     # CLI 与 MCP stdio server
│  ├─ lib/                         # tool · pmx · bone-mapper · planner · verifier · registry · scanner · profiles ...
│  └─ test/assistant.test.mjs      # Node 内置测试（9 项）
├─ toolkit/
│  ├─ common/                      # 共享引擎：source.py · adaptive_rig.py · io_utils.py
│  ├─ re4r/                        # RE4R 后端
│  │  ├─ pipeline.py               #   阶段编排与报告汇总
│  │  ├─ slots.py                  #   cha0..cha6 槽位 / 路径 / 别名
│  │  ├─ prepare.py                #   权重 · 贴图策略 · 物理计划 · 保护骨计划 · 鞋底探针
│  │  ├─ chain_gen.py              #   .chain.53 纯 Python 编解码 + 预设 + 碰撞笼 + Link
│  │  ├─ guard_bones.py            #   44 根闭式零权重保护骨
│  │  ├─ cutscene_guard.py         #   Cutscene Guard Lua addon 生成
│  │  ├─ bl_extract.py / bl_write_meshes.py / bl_convert_textures.py / bl_build_mdfs.py
│  │  ├─ bl_audit_physics.py / render_readback.py / package.py / bl_common.py
│  │  └─ templates/cutscene_guard_generic.lua
│  ├─ re6/                         # RE6 后端
│  │  ├─ pipeline.py · source_export.py · master.py · bind.py · atlas.py
│  │  ├─ package.py · readback.py · render_studio.py · deploy.py · re6core.py
│  ├─ assistant.py                 # 调用 re6-mod-assistant 的薄封装
│  └─ tests/                       # unittest：72 项（5 个测试文件）
├─ docs/                           # 流程、格式与专项验收文档
├─ examples/warfarin/              # 真实模型样例工程（仅作验证，不是工具本体）
├─ LICENSE                         # MIT
└─ README.md
```

### 设计原则

- **模型无关**：通用代码只处理语义角色、配置和母版结构；模型专属取舍来自 CLI 参数或自动推导。
- **母版只提供模板**：骨架、`.mdf2` 模板、`.mmtr`、隐藏支撑 ARC、Menu 槽位来自母版；不继承母版角色的外观修正，产物会断言不残留母版角色名。
- **确定性**：顶点顺序、材质顺序、预设选择与打包顺序可复现，相同输入得到相同输出。
- **只读优先与可回滚**：规划 / 校验只读；RE4R 转换不写游戏目录；RE6 部署有备份与回滚。
- **以最终 ZIP 为验证对象**：所有审计都针对打包后的候选 ZIP 或回读结果，而不是中间工作目录。

---

## 环境与安装

### 环境要求

| 组件 | 版本 / 要求 | 用途 |
|---|---|---|
| Windows 10 / 11 | 默认工具路径按 Windows 布局 | 运行环境（其他系统需调整下述 Blender 插件路径常量） |
| Python | 3.10+（已在 3.13 验证） | `convert.py` 与 `toolkit` |
| Python 包 | `numpy`、`Pillow`；`psutil`（可选，RE6 部署进程检测） | 数值计算、图像处理 |
| Node.js | ≥ 18（零第三方依赖） | `re6-mod-assistant` |
| Blender | 4.3 | 无头导出、写 `.mesh`、贴图转码、MDF、回读与 Cycles 渲染 |
| Blender 扩展 **MMD Tools** | — | 读取 PMX |
| Blender 扩展 **RE Mesh Editor** + **Modding Toolkit** | 含 `texconv_native` | RE4R `.mesh` / `.mdf2` / `.tex` 读写与 BC7 转码 |
| Blender 扩展 **RE6 Model Editor** | `core.arc / bc / tex / mrl / mod211 / model / validate` | RE6 `.mod` / `.arc` / `.tex` / `.mrl` 读写与回读 |
| **Code X GUI** | `codex_re6_tex_codec`、`RevilToolset` | RE6 TEX 解码校验与 MOD 回读 |
| **FluffyQuack ARCtool** | `ARCtool.exe` | RE6 ARC 解包 / 重打包 |
| **7-Zip** | `7z.exe` | 压缩包完整性测试（可选） |
| **REFramework**（游戏侧） | 仅运行时需要 | RE4R 的 LIL_TOON 光照脚本与 Cutscene Guard Lua 依赖 |

> 外部工具不随仓库分发，请自行准备。仓库默认按本机布局设置路径，Python 侧可用下列环境变量覆盖；Blender 侧脚本（`bl_common.py`、`bl_convert_textures.py`、`bl_build_mdfs.py`、`render_studio.py`）默认硬编码 `D:\tools\blender\portable\scripts\addons`、`D:\tools\blender\portable\extensions\user_default\re6_model_editor` 与 `D:\tools\arctool\codex-gui`，如安装位置不同请修改对应常量或按相同布局放置。

### 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `CONV_BLENDER` | `D:\tools\blender\blender.exe` | Blender 可执行文件 |
| `CONV_BLENDER_ADDONS` | `D:\tools\blender\portable\scripts\addons` | Blender 插件目录 |
| `CONV_RE6_EDITOR` | `D:\tools\blender\portable\extensions\user_default\re6_model_editor` | RE6 Model Editor 目录 |
| `CONV_CODEX_GUI` | `D:\tools\arctool\codex-gui` | Code X GUI 目录 |
| `CONV_ARCTOOL` | `D:\tools\arctool\fluffyquack\ARCtool.exe` | ARCtool |
| `CONV_7Z` | `D:\tools\7zip\7z.exe` | 7-Zip |
| `CONV_ASSISTANT_CLI` | `<repo>/re6-mod-assistant/cli.mjs`（缺失时回退 `~/re6-mod-assistant/cli.mjs`） | 助手 CLI 入口 |
| `CONV_RE6_STOCK_ARCS` | — | RE6 原版 ARC 目录（未传 `--stock-arc-dir` 时使用） |
| `RE6_GAME_DIR` | — | `toolkit.re6.deploy` 的 `--game` 默认值 |

`re6-mod-assistant` 自身还支持 `MOD_ASSISTANT_DATA_DIR` / `RE6_MOD_DATA_DIR`、`RE4R_FLUFFY_INSTALLED_INI`、`MOD_ASSISTANT_7Z_PATH` 等变量（详见 [`re6-mod-assistant/README.md`](re6-mod-assistant/README.md)）。

### 获取与自检

```powershell
git clone https://github.com/1kang12345/re-mod-converter.git
cd re-mod-converter

# 安装 Python 依赖（Blender 侧由插件自带）
pip install numpy Pillow psutil

# 自检：Node 助手 9 项 + Python toolkit 72 项
node --test re6-mod-assistant/test/assistant.test.mjs
python -m unittest discover -s toolkit/tests -t . -v
```

> Python 测试中有 17 项依赖本机真实样例素材（Warfarin 导出 / 预设 / 高个代理样本），缺少素材时会自动 `skipped`，其余测试照常运行；全部 72 项在完整素材环境下可通过。

---

## 使用教程

### 步骤 0：准备母版

- **RE4R**：准备一个与目标角色同槽位的已验收 Fluffy MOD ZIP（包含主包，最好同时包含 `addonfor` 指向主包的 `LIL_TOON` addon；例如带 `LIL_TOON` 的里昂替换包）。母版用于提供目标骨架模板、`.mdf2.32` 模板、`.mmtr` 着色器、隐藏支撑 ARC 与 Menu 槽位，本工具不会继承其角色外观。
  - 若母版 `cha000.skeleton.5` 自带 `*_end` 保护骨，`--guard-bones auto` 会自动注入 44 根保护骨；若母版骨架不含 `*_end` 骨（如 Shu），`auto` 会自动跳过保护骨以避免与母版骨架层级错位（也可用 `--guard-bones on` 强制）。
  - `LILTOON` addon 从母版 addon 的 `.mdf2` / `.mmtr` 模板生成；想启用 `LIL_TOON` 效果时请选用带 `LIL_TOON` addon 的母版。
- **RE6**：准备同角色的已验收 MOD ZIP（`--master`），或直接使用原版游戏的 DX9 ARC 目录（`--master-dir`）。

### 步骤 1：只读体检与规划（可选但推荐）

```powershell
cd re6-mod-assistant

# 只读体检：姿态、权重、材质、缺贴图、骨骼预映射与未知加权骨
node cli.mjs inspect --source "<模型.pmx 或 .zip>" --game re4r

# 生成方案并导出 X->Y 骨名映射预设
node cli.mjs plan --game re4r --source "<模型.pmx>" --target leon --master "<母版.zip>" --write-preset --json

# 离线校验候选包（可带 Fluffy installed.ini 做互斥冲突审计）
node cli.mjs verify --candidate "<候选包.zip>" --game re4r --installed-ini "<Fluffy>\Games\RE4R\installed.ini"
```

`convert.py` 会自动调用 `plan --write-preset` 与最终 `verify`，因此步骤 1 只是提前发现问题；如需跳过助手步骤可加 `--no-assistant`。

### RE4R 转换教程

```powershell
cd <repo>
python convert.py --game re4r `
  --source "D:\models\Alice\Alice.pmx" `
  --target leon `
  --master "D:\masters\MasterLeon.zip" `
  --out "D:\work\alice_re4r" `
  --name "Alice_RE4R_Leon" --version "1.0" `
  --physics auto --cutscene-guard --head-scale auto --guard-bones auto
```

常用可选项：

- `--proportion fit_target`（默认，贴合目标骨骼防穿模）/ `--proportion preserve_proportion`（保留源比例）；
- `--head-scale auto`（默认，自动收敛 Q 版大头）/ `--head-scale none` / `--head-scale 0.90`；
- `--physics auto`（默认，自动生成 `.chain.53`）/ `--physics off`；
- `--cutscene-guard`：额外打包 `Cutscene Guard` addon（`Cutscene_Neck.lua` + `Cutscene_Feet.lua`）；
- `--translucent "glass=skip,veil=keep"`：覆盖半透明材质默认策略（默认全部转 `opaque`）；
- `--installed-ini "<Fluffy>\Games\RE4R\installed.ini"`：只读审计与当前已启用 MOD 的冲突。

产物目录：

| 路径 | 内容 |
|---|---|
| `<out>/dist/<name>.zip` | Fluffy 候选包：主包 + `<name> (LILTOON)` addon + 可选 `<name> (Cutscene Guard)` addon |
| `<out>/reports/pipeline.json` | 全流程审计主报告（母版、预设、rig、分件、贴图、物理、保护骨、鞋底探针、回读、ZIP 审计、SHA-256） |
| `<out>/reports/plan.md`、`preset.json`、`verify_re4r.json` | 助手规划、骨名映射预设与离线校验结果 |
| `<out>/compare/*.png` | Blender Cycles 回读预览图（默认 6 机位） |
| `<out>/readback/readback_report.json` | 回读审计：`unweightedVertices`、`maxInfluences`、`uv_upright_check`、`tex_roundtrip`、`physics`、`pose_check` |
| `<out>/logs/*.log` | 每一步外部调用的完整日志 |
| `<out>/work/` | 源导出、母版解包、模板、中间 `.mesh` / `.tex` / `.mdf2` / `.chain.53` 与 `installed_sim` |

候选包内三个 Fluffy 组件（启用顺序：主包 → LILTOON → Cutscene Guard）：

| 组件 | 作用 |
|---|---|
| `<name>` | 主体：`cha000_00/10/20` 网格、基础 `.mdf2.32`、BC7 贴图、`.chain.53` 物理链与同步链、`modinfo.ini`、`preview.png` |
| `<name> (LILTOON)` | `addonfor=<name>`：LIL_TOON `.mdf2.32` 覆盖、两态 `RimColor`、抗塑料锁与 `lil_toon_light_re4.lua` 等（需 REFramework 与主包） |
| `<name> (Cutscene Guard)` | 可选：`reframework/autorun/Cutscene_Neck.lua`、`Cutscene_Feet.lua`（需 REFramework） |

### RE6 转换教程

```powershell
# A. 已验收 MOD 母版 ZIP
python convert.py --game re6 `
  --source "D:\models\Alice\Alice.pmx" --target leon `
  --master "D:\masters\MasterRE6Leon.zip" --out "D:\work\alice_re6"

# B. 原版游戏 ARC 目录直转（沿原版骨架，自动隐藏原版分离部件）
python convert.py --game re6 `
  --source "D:\models\Alice\Alice.pmx" --target leon `
  --master-dir "D:\Steam\steamapps\common\Resident Evil 6\nativePC\arc\DX9" `
  --stock-arc-dir "D:\Steam\steamapps\common\Resident Evil 6\nativePC\arc\DX9" `
  --out "D:\work\alice_re6_retail"
```

产物目录：

| 路径 | 内容 |
|---|---|
| `<out>/package/<name>.zip` | 候选 MOD 包（`<name>/nativePC/arc/DX9/*.arc` + `modinfo.ini` + `Readme.txt`） |
| `<out>/reports/pipeline.json` | 主报告（目标发现、骨架分组、绑定与手部路由、图集统计、ARC 差分、回读） |
| `<out>/reports/re6_target_discovery.json` | 目标 ARC 骨架签名 / 活跃材质 / 手部模板 / 支撑组件 |
| `<out>/reports/re6_body_atlas.png`、`re6_hand_atlas.png`、`materials*.json`、`atlas_stats*.json` | 图集预览与材质映射表 |
| `<out>/reports/rig_group_*.json`、`hands_group_*.json` | 各骨架组绑定与手部报告 |
| `<out>/work/`、`<out>/logs/` | 中间产物与日志 |

### 安装与部署

#### RE4R（Fluffy Mod Manager）

1. 关闭其他同角色底模及其全部 addon（角色替换 MOD 互斥；`Dead Weight`、`Infinite Ammo` 等非替换 MOD 与 REFramework 保持启用）。
2. 把 `<out>\dist\<name>.zip` 复制到 `<Fluffy>\Games\RE4R\Mods\`（Fluffy 快捷键或刷新；若列表未更新可删除 `ModinfoCache.bin` 与 `ModPackagesCache.bin` 后重启 Fluffy）。
3. 按顺序启用：主包 → `(LILTOON)` addon → `(Cutscene Guard)` addon（如已打包）。
4. 以 `installed.ini`、游戏目录文件与哈希为准核对启用结果；本工具不会自动写 RE4R 游戏目录或 Fluffy 配置。

#### RE6（内置安全部署器）

适用于任意 `<Top>/nativePC/arc/DX9/*.arc` 结构的 RE6 MOD ZIP：

```powershell
python -m toolkit.re6.deploy "<mod.zip>" status  --game "<RE6 游戏根目录>"
python -m toolkit.re6.deploy "<mod.zip>" install --game "<RE6 游戏根目录>"
python -m toolkit.re6.deploy "<mod.zip>" restore --game "<RE6 游戏根目录>"
```

- `status` 只读，逐文件判定为 package / original / other；
- `install` 在检测到游戏或管理器进程运行时拒绝执行；首次安装自动备份原文件与 `manifest.json`，替换后逐文件 SHA-256 校验，失败自动回滚；
- `restore` 把备份的原文件放回、删除安装时新增的文件；遇到被外部修改过的「未知状态」会拒绝操作；
- `--game` 缺省时读取 `RE6_GAME_DIR`。

### 续跑与回读

| 场景 | 用法 |
|---|---|
| 重新生成预览图 / ZIP，不重跑转换 | `--render-only`（复用已有 `<out>/work` 中的 `prep` 与 `installed_sim`） |
| 跳过 Cycles 回读渲染（最快） | `--skip-render`（RE4R）/ `--skip-readback`（RE6） |
| 调整 Cycles 机位或采样 | `--shots front,back,face_detail`、`--samples 64` |
| 复用已导出的源数据 / 模板 | `--reuse-export`、`--reuse-templates` |
| 跳过助手 plan / verify | `--no-assistant` |

### 命令行参数参考

`python convert.py` 支持的全部参数：

| 参数 | 适用 | 默认值 | 说明 |
|---|---|---|---|
| `--game` | 全部 | 必填 | `re4r` 或 `re6` |
| `--source` | 全部 | 必填 | 源 PMX 路径 |
| `--target` | 全部 | 必填 | 目标角色（英文 / 中文 / 槽位名） |
| `--master` | 全部 | RE4R 必填 | 母版 ZIP（RE4R 同槽位 Fluffy 包；RE6 已验收母版） |
| `--master-dir` | RE6 | — | 原版 RE6 ARC 目录（与 `--master` 二选一） |
| `--out` | 全部 | 必填 | 输出工作目录 |
| `--name` | 全部 | 自动生成 | MOD 名（默认 `<prefix>_RE4R_<TARGET>_v<version>`） |
| `--version` | 全部 | RE4R `0.3-RC3` / RE6 `0.4-universal` | 版本号字符串 |
| `--proportion` | 全部 | `fit_target` | `fit_target` / `preserve_proportion` |
| `--translucent` | 全部 | 空 | `材质名或序号=skip\|opaque\|keep`，逗号分隔 |
| `--stock-arc-dir` | RE6 | 自动探测 | 原版 RE6 DX9 ARC 目录（MRL 常量块补丁） |
| `--samples` | RE4R | `32` | Cycles 渲染采样数 |
| `--shots` | RE4R | 6 机位 | 逗号分隔机位列表 |
| `--skip-render` | RE4R | 关 | 跳过 Blender 回读与渲染 |
| `--skip-readback` | RE6 | 关 | 跳过回读审计 |
| `--reuse-export` | 全部 | 关 | 复用已有 `work/export/source.json` |
| `--reuse-templates` | RE4R | 关 | 复用已有 `work/template_info.json` |
| `--installed-ini` | RE4R | — | Fluffy `installed.ini`，只读冲突审计 |
| `--no-assistant` | 全部 | 关 | 跳过助手 plan / verify |
| `--no-7z` | RE6 | 关 | 跳过 `7z t` 完整性测试 |
| `--render-only` | RE4R | 关 | 仅用已有工作目录重跑回读渲染、ZIP 与审计 |
| `--physics` | RE4R | `auto` | `auto` 生成 `.chain.53`；`off` 跳过 |
| `--liltoon-shadow` | RE4R | `pink` | `pink`（暖粉防脏阴影）/ `neutral` |
| `--cutscene-guard` | RE4R | 关 | 额外打包 Cutscene Guard addon |
| `--head-scale` | RE4R | `auto` | `auto` / `none` / 浮点数（`[0.65, 1.35]`） |
| `--guard-bones` | RE4R | `auto` | `auto`（母版骨架含 `*_end` 才注入）/ `on` / `off` |

也可直接调用各模块入口：

```powershell
python -m toolkit.re4r.pipeline --source "<model.pmx>" --target leon --master "<master.zip>" --out "<out>"
python -m toolkit.re6.pipeline --source "<model.pmx>" --target leon --master "<master.zip>" --out "<out>"
node re6-mod-assistant/cli.mjs help
node re6-mod-assistant/mcp-server.mjs
```

---

## 能力边界与适用范围

以下边界是刻意的工程取舍，明确写出便于评估是否适合你的场景：

### 支持范围

- **输入格式**：PMX 2.0 / 2.1 模型与常规 PNG / JPG / TGA 贴图（经 Blender + MMD Tools 导出）。不直接读取 VRM / FBX / GLB；其他格式请先在 MMD / Blender 中转成 PMX。
- **游戏版本**：RE4R 针对当前 RE Engine 文件版本（`.mesh.221108797`、`.mdf2.32`、`.tex.143221013`、`.chain.53`）与 7 个角色槽位；RE6 针对 Steam PC DX9 的 `.arc / .mod / .tex / .mrl` 与 8 个角色槽位。游戏大版本更新若变更文件版本号或结构，需要同步更新工具常量与模板。
- **替换范围**：角色主体替换（身体 + 脸 + 头发 + 贴图 + 材质 + 物理）；RE4R 支持额外的 `LIL_TOON` 材质覆盖与 `Cutscene Guard` 过场保护。
- **不做的事**：不新增角色槽位、不更换目标骨架拓扑、不生成新的面部 Morph / BlendShape、不做独立手指动画、不保留 MMD 刚体关节（物理在 RE4R 侧改写为 `.chain.53`）；不生成语音 / 音频 MOD（助手仅对 RE6 语音包做 WAV 体检与规划）；不启动或操控游戏。
- **母版依赖**：RE4R 需要同槽位母版提供骨架与材质模板；`--guard-bones auto` 是否注入保护骨取决于母版 `cha000.skeleton.5` 是否使用 `*_end` 骨。RE6 需要已验收母版或原版 ARC 目录。

### 自动化启发式与手动覆盖

大部分分件与取舍由通用规则自动完成：按顶点权重的身体 / 脸 / 头发分类、按几何特征选取主脸、自动跳过重合的换脸副本与透明表情贴片、自动跳过零 alpha 隐藏材质、共享贴图去重、>65,535 顶点材质自动空间分块。少数极端模型可通过 CLI 显式覆盖：`--translucent`、`--proportion`、`--head-scale`、`--physics off`、`--guard-bones on|off`、`--liltoon-shadow`。

### 离线验证与实机验证

- 回读与 Cycles 预览通过 RE Mesh Editor 和 Blender 验证结构、权重、UV、贴图解码往返与物理链二进制，能提前拦住绝大多数翻车问题；LIL_TOON 光照与 Cutscene Guard 行为依赖游戏内 REFramework，**最终观感与过场表现仍以实机为准**。
- 同角色替换 MOD 互斥；启用新包前需停用同角色其他底模及其 addon，并保留旧压缩包以便切回。
- 仓库不含任何游戏素材、第三方模型、贴图、母版或成品 ZIP；外部 Blender 插件与工具需自行安装。默认路径按 Windows 布局，其他系统需调整前述路径常量。

---

## 测试与验证

### 自动化测试

```powershell
# Node：re6-mod-assistant（9 项）
node --test re6-mod-assistant/test/assistant.test.mjs

# Python：toolkit（72 项；缺少本地样例素材时其中 17 项自动 skipped）
python -m unittest discover -s toolkit/tests -t . -v
```

| 测试文件 | 数量 | 覆盖重点 |
|---|---:|---|
| `toolkit/tests/test_universal.py` | 22 | 语义角色映射、top-4 权重归一化、MaxRects 装箱、高光保色相压限、动态图集、中性法线、UV 回归、AdaptiveRig（A-pose / fit_target / preserve_proportion / 头部锚点 / 30 指骨对齐 / auto head_scale）、无硬编码守卫、确定性、CLI |
| `toolkit/tests/test_re4r_physics.py` | 15 | MMH3 与 `hash_wide` 已知值、物理预设、真实样本解析交叉校验与字节级 round-trip、160/185 身高碰撞笼缩放、最小半径、缺失手指骨的头发碰撞适配、闭合环 / 开口列 / 间距阈值、物理抽取集成 |
| `toolkit/tests/test_ryouka_upgrades.py` | 10 | 44 保护骨闭式公式与不变量、8 点鞋底探针与 Lua 注入、两态 `RimColor` 与抗塑料锁、分层碰撞笼 / 新预设 / 开口披风 Link、长裙腿部碰撞与面板限折、>65,535 顶点分块、重合换脸层 / 零 alpha 隐藏层 / 小表情贴片自动跳过、探针异常布料点过滤、直系头骨优先于折叠发根 |
| `toolkit/tests/test_re6_multichar.py` | 12 | 全角色槽位路径、槽位解析、三档手指路由、辅助骨分权 / 折叠、原版 18 ARC 分组、原版基线计划、单骨架组与手模板、MRL 活跃材质发现、body_fingers / wrist_fold 绑定、无 51 骨 / 材质哈希硬编码 |
| `toolkit/tests/test_re6_deploy.py` | 13 | 包读取与顶层校验、`status`、`install` 校验与 `restore`、切换包后恢复原版、新增文件恢复删除、未知状态拒绝、运行中进程拒绝、替换失败回滚、CLI JSON |
| `re6-mod-assistant/test/assistant.test.mjs` | 9 | PMX 体检 / 规划 / 预设 / 校验流程、PMX 骨骼附加标志解析回归、RE6 + RE4R 验证器与 `installed.ini` 冲突、母版注册表、扫描器、MCP stdio server `structuredContent`、真实样本烟测 |

### 真实模型实测记录

| 实测模型 | 路线 | 结果摘要 |
|---|---|---|
| **华法琳（Warfarin）** | RE6 → 雪莉、RE6 → 里昂、RE4R → 里昂 | 三条路线端到端验证，`examples/warfarin/` 保留参考实现；RE6 实机截图见[效果展示](#效果展示) |
| **Claude 大小姐** | RE4R → 里昂（RC1–RC4 迭代） | 75,474 顶点 / 103,317 三角 / 849 骨；长裙物理链在 RC3–RC4 重做；实机画面见[效果展示](#效果展示) |
| **归溟幽灵鲨** | RE4R → 里昂（RC1–RC4，已实机验证并迭代修复） | 88,842 顶点 / 523 骨 / 37.4° A-pose；44 根保护骨；35 条自动物理链；44 材质共用 7 张源图自动去重，包体 149.1 MB → 42.5 MB；实机问题驱动修复帽子物理误识别、下巴颈权重误染与肩部尖角 |
| **史尔特尔：缤纷奇境** | RE4R → 里昂（RC1） | 298,418 顶点 / 660 骨 / 53.3° A-pose 压力测试；`bblack`（8.3 万顶点）拆 2 块、`mmd_clo`（17.6 万顶点）拆 3 块；38 条自动物理链；44 根保护骨回读误差 `2.22e-16` |

> 以上为本地真实转换记录，模型与产物不随本仓库分发。

---

## 文档与样例

| 文档 | 内容 |
|---|---|
| [`docs/PIPELINE.md`](docs/PIPELINE.md) | 通用流程、阶段输入输出与工作原则 |
| [`docs/CONVERSION_SPEC.md`](docs/CONVERSION_SPEC.md) | 转换工程配置（conversion profile）设计 |
| [`docs/RE4R_PIPELINE.md`](docs/RE4R_PIPELINE.md) | RE4R 路线与包结构说明 |
| [`docs/RE6_PIPELINE.md`](docs/RE6_PIPELINE.md) | RE6 路线：ARC / `.mod` / `.tex` / `.mrl` |
| [`docs/RE6_MOD_GUARDRAILS.md`](docs/RE6_MOD_GUARDRAILS.md) | RE6 MOD 制作守则（范围控制与验收门槛） |
| [`docs/UV_BUG_ANALYSIS.md`](docs/UV_BUG_ANALYSIS.md) | RE4R UV 翻转 Bug 根因与修复记录 |
| [`docs/PHYSICS_RC3_REPORT.md`](docs/PHYSICS_RC3_REPORT.md) | RE4R `.chain.53` 自动物理链与验收记录 |
| [`docs/showcase/README.md`](docs/showcase/README.md) | 效果展示：MMD 原模型 → 转换渲染 → 实机对照、展示板与 B 站视频分镜建议 |
| [`toolkit/README.md`](toolkit/README.md) | 转换执行层模块明细 |
| [`re6-mod-assistant/README.md`](re6-mod-assistant/README.md) | 只读助手的功能、目录、快速上手与配置 |
| [`examples/README.md`](examples/README.md)、[`examples/warfarin/README.md`](examples/warfarin/README.md) | 样例工程与运行顺序 |

> `docs/` 中的部分文档是阶段性设计与验收记录，最新行为以源码、`reports/pipeline.json` 与本 README 为准。

---

## 常见问题

**Q：为什么 RE4R 必须提供母版？**
A：母版提供目标角色的骨架模板、`.mdf2` 材质模板、`.mmtr` 着色器、隐藏支撑 ARC 与 Menu 槽位；本工具只替换主体网格、贴图与材质，不会凭空生成这些游戏结构。

**Q：为什么我的模型没有注入 44 根保护骨？**
A：`--guard-bones auto` 只在母版 body 骨架本身使用 `*_end` 保护骨时注入，以保证与母版 `cha000.skeleton.5` 层级一致；如需强制注入用 `--guard-bones on`，或换用带 `*_end` 骨架的母版。

**Q：转出来的脸发灰 / 像塑料？**
A：请使用带 `LIL_TOON` addon 的母版并确保游戏装有 REFramework；`LILTOON` addon 默认应用暖粉防脏阴影（`pink`）、脸/身两态 `RimColor` 与抗塑料锁，并依赖 `lil_toon_light_re4.lua` 提供场景主光。也可用 `--liltoon-shadow neutral` 切换中性阴影。

**Q：转换很慢？**
A：最耗时的是最后的 Blender 回读与 Cycles 渲染。可先 `--skip-render` 快速出 ZIP，之后用 `--render-only` 补渲染；或降低 `--samples`。

**Q：贴图上下颠倒 / 脸部暗纹跑到头顶怎么办？**
A：管线已内置文件级 UV 约定修复与主脸 UV 回归断言（`prepared.json` 的 `uv_regression`）；若断言触发，请检查源 PMX 的 UV 或 Blender 插件版本。

**Q：怎么切回旧 MOD？**
A：RE4R 在 Fluffy 中停用新包并启用旧包即可（旧压缩包请保留）；RE6 执行 `python -m toolkit.re6.deploy "<旧包.zip>" install --game "<RE6 根目录>"`，或先 `restore` 恢复原版再安装。

**Q：`re6-mod-assistant` 和 `toolkit` 是什么关系？**
A：助手只做只读体检、规划与校验；`toolkit` 通过 `toolkit/assistant.py` 调用它获取骨名映射预设并做最终候选包校验（可用 `CONV_ASSISTANT_CLI` 指定其他副本）。

**Q：可以直接在其他游戏上复用吗？**
A：转换后端是按游戏引擎与文件格式编写的，目前内置 RE4R 与 RE6；`re6-mod-assistant` 的规划 / 校验层支持通过 `<dataDir>/profiles/*.json` 扩展新游戏 Profile。`toolkit/common` 的语义角色解析与自适应绑定引擎与游戏无关。

---

## 许可证与声明

- 代码以 [MIT License](LICENSE) 开源（Copyright 2026-2027 1kang12345）。
- 游戏素材、第三方角色模型、贴图、母版 MOD 的版权归各自权利人所有；**本仓库不包含它们**。
- 转换与分发前请自行核对原作者借物表、母版与游戏素材的分发许可；本项目仅供本地学习与测试。
