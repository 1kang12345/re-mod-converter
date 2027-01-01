# 总流程：从 3D 模型到可安装 MOD

> 适用对象：RE6（PC / DX9）路线已跑通；RE4R（RE Engine + Fluffy）路线在建设中。
> 两条路线共用前半段：体检 → 规划 → X→Y 骨骼映射预设。

## 0. 工作原则（防跑偏）

完整守则见 [`RE6_MOD_GUARDRAILS.md`](RE6_MOD_GUARDRAILS.md)，核心只有几条：

1. **先写任务合同再动手**：源模型、目标角色与槽位、母版/参考包、第一版范围、验收方式、最大反馈轮次都要写明，用户确认后才进入制作。
2. **第一版只做主体替换**：导入 PMX → 对齐目标骨架/身高 → 权重映射 → 贴图图集 → 打包。不顺手加物理、表情、独立手指、美化或换骨架。
3. **只走已验证路线**：不自写二进制 MOD 写入器，不临时换骨架；换路线要先征得用户同意。
4. **显式覆盖**：材质白名单 + 丢弃原因表；未知材质、未知加权骨、缺失贴图必须报错或显式列出，不静默跳过。
5. **助手只做离线产物**：不改游戏、不启动或操控游戏；**实机测试由用户亲自操作**。没有实机确认前只能叫「候选包」。
6. **每轮改动可度量**：只改被点名的区域；其他区域顶点、权重、UV、拓扑差异必须为 0，并保留审计记录。
7. **从最终 ZIP 回读**：所有校验对象都是最终打包后的 ZIP，不是工作目录；打包后任何改动都会让之前的校验失效。

## 1. 阶段总览

| 阶段 | 工具 | 输入 | 输出 | 写盘范围 |
|---|---|---|---|---|
| ① 体检与规划 | `re6-mod-assistant`：`inspect` / `plan` | 源 PMX（或 zip / rar / 7z / 目录）+ 目标角色 + 已登记母版 | 方案 Markdown、骨名映射预设 JSON | 只读（`inspect` / `verify` 无副作用） |
| ② 源导出 | Blender + MMD Tools：`source.py` | PMX + 贴图 | `source.npz`、`source.json` | 工程目录 |
| ③ 图集与 TEX | `atlas.py` + `bc` / `tex` + Code X | `source.json`、源贴图 | 4096² 图集 PNG / DDS、`.tex` | 工程目录 |
| ④ 几何与绑定 | `bind.py` + `shoulder.py` + `mod211` / `model` | `source.npz`、`preset.json`、母版 `.mod` | 新 `.mod`、`geometry.json`、`binding.json` | 工程目录 |
| ⑤ 打包 | `package.py` + ARCtool | 母版 ARC、`.mod`、`.tex`、MRL | 候选 ZIP、`manifest.json` | 工程目录 |
| ⑥ 回读与审计 | `readback.py` / `audit.py` / `measure.py` / `preview.py` | 候选 ZIP | 审计 JSON、日志、回读渲染 PNG | 工程目录 |
| ⑦ 部署 | `deploy_rc*.py` | 候选 ZIP + 游戏目录 | 备份、`verified.json` | **唯一会写游戏目录的脚本** |

## 2. 阶段 ①：体检与规划（re6-mod-assistant）

`re6-mod-assistant` 是零依赖的 Node.js 工具（CLI + MCP stdio server），提供 7 个只读动作：

| 动作 | 用途 |
|---|---|
| `inspect` | PMX 深度体检：姿态（A-pose / T-pose 判定与下垂角）、包围盒、未加权 / 超 4 骨 / BDEF·SDEF·QDEF 权重统计、每材质双面后唯一顶点数 vs 65,535 上限、半透明 / 描边材质、缺失贴图、X→Y 骨骼预映射与未知加权骨；也可读 WAV 语音包 |
| `plan` | 结合母版/基准包与真实体检结果生成定制方案（合同草案、必做 / 不做、验收门槛）；`--write-preset` 导出 X→Y 骨名映射 JSON |
| `verify` | 离线校验候选 ZIP：RE6 槽位 / ARC / 重复条目 / `modinfo.ini` / 与母版文件清单 diff；RE4R Fluffy `modinfo.ini` / `addonfor` / `natives/STM` / `reframework` 检查与 `installed.ini` 互斥冲突审计 |
| `register_master` | 把本地已验收母版登记到 `<dataDir>/masters.json`（SHA-256 + 文件统计） |
| `masters` / `knowledge` / `scan` | 查看游戏 Profile 与母版 / 输出规格总览 / 扫描本地案例目录 |

### X→Y 骨骼预映射

体检结果会按目标骨架的词库（日 / 中 / 英 / MMD / Mixamo / VRM / RE Engine）把源骨分类：

- **directMap**：直接映射到目标骨（如 `上半身2 → spine_1`）；
- **foldToAncestorMap**：没有独立目标骨时折叠到祖先骨（如手指合并到手部、裙摆挂到骨盆）；
- **次级 / 物理 / 辅助骨**：头发、衣摆、饰品等按预设折叠或沿父链归属；带权辅助骨按父链补齐；
- **unknown weighted bones**：必须为空，否则方案会阻断并列出。

**华法琳（Warfarin.pmx）实测**：268 骨（真实加权 244）、51,645 顶点 / 62,026 三角、24 材质、20 贴图；A-pose（双下垂约 56.4°）；未加权 0；RE6 雪莉路线 244 根加权骨全部可解（73 直映 + 157 折叠 + 14 辅助骨父链补齐），19 根必需核心骨 19/19；RE4R 路线直映 86 根（含 30 根手指骨）。

## 3. 阶段 ②~⑦ 概要

详细脚本、参数、公式和校验门槛见 [`RE6_PIPELINE.md`](RE6_PIPELINE.md)；RE4R 路线现状见 [`RE4R_PIPELINE.md`](RE4R_PIPELINE.md)。

- **② 源导出**：Blender 里用 MMD Tools 读 PMX 原始数据（不焊接、不含 IK / 法杖），统一左右手系（`[1,1,-1]`）、修正面朝向、归一化权重，存成 `source.npz` + `source.json`。
- **③ 图集与 TEX**：把 24 个材质排进 4096×4096 的 8×8 网格（512 像素一格，每格内缩 24 像素防止双线性采样渗色），白名单跳过透明玻璃罩；编成 BC1 / DXT1、13 级 mip 的 RE6 `.tex`（沿用母版 `.tex` 头）；用 Code X 独立解码确认 DDS 载荷一致。
- **④ 几何与绑定**：解析母版 `.mod`（51 骨、绑定矩阵、材质表不动），把源网格按预设权重映射到目标骨；按目标身高/肩高做分段仿射适配（头整体刚性、手臂分段旋转、肩部混合旋转反解、披风下摆权重渐进转移到骨盆）；`shoulder.py` 在 0°~80° 多个手臂角度下约束披风三角形面积与朝向；最多 4 骨权重量化；按材质组拆子网格并复制反面（每子网格 ≤ 65,535 顶点）。
- **⑤ 打包**：用母版 29 个 ARC 做底，ARCtool 解包 → 替换 4 个剧情身体 `.mod` + `MenuJake` 中的雪莉 `.mod`、13 个贴图包里的图集 `.tex`、修正 20 份 `.mrl` 的 MAT3 材质块 → ARCtool 按原清单顺序重打包 → 逐条目哈希核对「只改了允许的条目」→ 打成单顶层目录 ZIP（`modinfo.ini` + `Readme.txt` + `nativePC/arc/DX9/*.arc`）。
- **⑥ 回读与审计**：从最终 ZIP 解包重做 ARCtool 解包、29 个 ARC / 1,286 个条目的顺序与哈希核对、RevilToolset `mod_to_gltf`、Blender（RE6 Model Editor importer）重导入 0 告警、7z 测试、`mod_assistant verify`，并对比上一版的量测指标与渲染逐像素一致。
- **⑦ 部署**：检查 `BH6.exe / RE6.exe / Modmanager.exe` 未运行 → 备份原文件并记录哈希 → 暂存校验 → 原子替换 → 安装后回读核对；支持 `status` / `restore`，异常时自动回滚。

## 4. 当前产物一览

| 产物 | 位置（本地工程） | 状态 |
|---|---|---|
| 雪莉 RC2 候选 ZIP | `Warfarin_RE6_Sherry/quality_rc2/dist/Warfarin_Sherry_RE6_v0.2_RC2.zip` | 离线审计通过，未安装，未进游戏 |
| 雪莉 RC1 / 诊断与棚拍 | `Warfarin_RE6_Sherry/`、`quality_rc2/compare/`、`dist/转换诊断.md` | 留档；RC2 修正肩部、下巴与袖口 |
| 里昂 RC1 候选 ZIP | `Warfarin_RE6_Leon/dist/Warfarin_Leon_RE6_v0.1_RC1.zip` | 已部署到本机（18 个 ARC 逐字节核对），待实机 |
| RE4R 方案与体检 | `Warfarin_RE4R_Leon/meta/` | 方案待确认；无候选包 |
| 本地母版登记 / 计划 | `%USERPROFILE%\RE6ModAssistant\` | 运行时数据，不入库 |

> 这些证据文件（审计 JSON、渲染图、回读结果、成品 ZIP）**不在本仓库中**——仓库只收录代码和文档。
