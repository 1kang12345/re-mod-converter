# 通用流程：从 3D 模型到可安装 MOD

本流程描述「任意 PMX 模型 + 目标游戏」共有的阶段；与具体游戏、具体模型绑定的细节分别放在
[`RE6_PIPELINE.md`](RE6_PIPELINE.md)、[`RE4R_PIPELINE.md`](RE4R_PIPELINE.md) 与转换工程配置里
（配置设计见 [`CONVERSION_SPEC.md`](CONVERSION_SPEC.md)）。

## 0. 工作原则

完整守则见 [`RE6_MOD_GUARDRAILS.md`](RE6_MOD_GUARDRAILS.md)，核心几条：

1. **先写任务合同再动手**：源模型、目标角色与槽位、母版/基准包、第一版范围、验收方式、最大反馈轮次都要写明，确认后才进入制作。
2. **第一版只做主体替换**：导入模型 → 对齐目标骨架 / 身高 → 权重映射 → 贴图图集 → 打包。不顺手加物理、表情、独立手指、美化或换骨架。
3. **只走已验证路线**：不自写二进制 MOD 写入器，不临时换骨架；换路线要先征得同意。
4. **显式覆盖**：材质白名单 + 丢弃原因表；未知材质、未知加权骨、缺失贴图必须报错或显式列出，不静默跳过。
5. **助手只做离线产物**：不启动或操控游戏；**实机测试由用户亲自操作**。没有实机确认前只能叫「候选包」。
6. **每轮改动可度量**：只改被点名的区域；其他区域顶点、权重、UV、拓扑差异应为 0，并保留审计记录。
7. **从最终 ZIP 回读**：所有校验对象都是最终打包后的 ZIP，不是工作目录；打包后任何改动都会让之前的校验失效。

## 1. 阶段总览

| 阶段 | 通用工具 | 输入 | 输出 | 通用性 |
|---|---|---|---|---|
| ① 体检与规划 | `re6-mod-assistant`：`inspect` / `plan` | 源 PMX（或 zip / rar / 7z / 目录）+ 目标角色 + 母版 | 方案 Markdown、`preset.json`（X→Y 骨名映射） | ✅ 游戏无关 |
| ② 源导出 | `toolkit/re6/source_export.py`（Blender + MMD Tools） | PMX + 贴图 | `source.npz`、`source.json` | ✅ 模型无关 |
| ③ 图集与贴图 | 游戏路线（见各路线文档） | `source.json`、贴图 | 游戏格式的图集贴图 | 按游戏规则 + 工程配置 |
| ④ 几何与绑定 | 游戏路线 | `source.npz`、`preset.json`、母版模型 | 目标格式模型文件 | 按游戏规则 + 工程配置 |
| ⑤ 打包 | 游戏路线 | 母版包、新模型、新贴图 | 候选 ZIP + 变更清单 | 按游戏规则 + 工程配置 |
| ⑥ 离线校验 | `re6-mod-assistant verify` + 路线审计 | 候选 ZIP | 校验报告、审计 JSON | ✅ 校验器游戏无关 |
| ⑦ 部署 | `toolkit.re6.deploy`（RE6）；Fluffy（RE4R） | 候选 ZIP + 游戏目录 | 备份、校验日志 | ✅ RE6 通用 |

每个阶段都只写自己工程目录内的文件；唯一会写入游戏目录的是第 ⑦ 阶段。

## 2. 阶段 ①：体检与规划（re6-mod-assistant）

`re6-mod-assistant` 是零依赖的 Node.js 工具（CLI + MCP stdio server），提供 7 个只读动作：

| 动作 | 用途 |
|---|---|
| `inspect` | PMX 深度体检：姿态（A-pose / T-pose 判定与下垂角）、包围盒、未加权 / 超 4 骨 / BDEF·SDEF·QDEF 权重统计、每材质双面后唯一顶点数 vs 65,535 上限、半透明 / 描边材质、缺失贴图、X→Y 骨骼预映射与未知加权骨；也可读 WAV 语音包 |
| `plan` | 结合目标游戏的 profile（骨名词典、槽位、包结构）与真实体检结果生成方案（合同草案、必做 / 不做、验收门槛）；`--write-preset` 导出 X→Y 骨名映射 JSON（`directMap` / `foldToAncestorMap` / `unresolved`） |
| `verify` | 离线校验候选 ZIP：RE6 槽位 / ARC / 重复条目 / `modinfo.ini` / 与母版文件清单 diff；RE4R Fluffy `modinfo.ini` / `addonfor` / `natives/STM` / `reframework` 检查与 `installed.ini` 互斥冲突审计 |
| `register_master` | 把本地已验收母版登记到 `<dataDir>/masters.json`（SHA-256 + 文件统计） |
| `masters` / `knowledge` / `scan` | 查看游戏 Profile 与母版 / 输出规格总览 / 扫描本地案例目录 |

### X→Y 骨骼预映射

按目标骨架的词库（日 / 中 / 英 / MMD / Mixamo / VRM / RE Engine）把源骨分类：

- **directMap**：直接映射到目标骨（如 `上半身2 → spine_1`）；
- **foldToAncestorMap**：没有独立目标骨时折叠到祖先骨（如手指合并到手部、裙摆挂到骨盆）；
- **次级 / 物理 / 辅助骨**：头发、衣摆、饰品等按预设折叠或沿父链归属；带权辅助骨按父链补齐；
- **unknown weighted bones**：必须为空，否则方案会阻断并列出。

典型健康值：未加权顶点 0、必需核心骨全部命中、未知加权骨 0；`foldToAncestorMap` 会随目标骨架粒度变化（目标骨越细，折叠越少）。

## 3. 阶段 ②：源导出（通用）

`toolkit/re6/source_export.py` 在 Blender（含 MMD Tools 扩展）里运行：

```powershell
blender -b --python-exit-code 1 -P toolkit/re6/source_export.py -- "<model.pmx>" "<out_dir>"
```

- 用 MMD Tools 的 `pmx.load()` 读原始 PMX：不焊接、不导入 IK / 物理 / morph；
- 坐标统一为 `[x, y, -z]`（左右镜像 + 前后翻转），顶点法线同变换；按顶点法线自动修正面朝向；
- 权重：BDEF1 / BDEF2 / BDEF4 / SDEF 展开为每顶点最多 4 个 `(bone, weight)` 并归一化；
- 按材质 `vertex_count // 3` 切分三角形区间；记录材质名、贴图文件名、diffuse、双面标记、区间、UV / 空间包围盒；
- 记录每根骨骼的位置、父索引、`hits`（加权顶点数）、`mass`（权重和）；
- 输出 `source.json` 与 `source.npz`（`v, n, uv, faces, ids, weights`）。

> 对同一份 PMX，该脚本与历史参考脚本输出的 `source.npz` / `source.json` 逐数组、逐字段一致。

## 4. 阶段 ③~⑤：按游戏路线执行

| | RE6（PC / DX9） | RE4R（RE Engine + Fluffy） |
|---|---|---|
| 贴图 | 4096² 网格图集 → BC1/DXT1、13 级 mip 的 `.tex` | 每材质 PNG → BC7 DDS → `.tex.<版本>` |
| 模型 | 绑到目标骨架（51 骨 Ada-core 或原版角色骨）→ `.mod`（`mod211`） | PMX 子网格 → `.mesh.<版本>` + `.mdf2.<版本>` 材质 |
| 打包 | ARCtool 按母版清单重打包 ARC → 单顶层目录 ZIP | Fluffy 目录结构（主包 + addon `addonfor`） |
| 详见 | [`RE6_PIPELINE.md`](RE6_PIPELINE.md) | [`RE4R_PIPELINE.md`](RE4R_PIPELINE.md) |

两套路线的**通用骨架**相同：比例适配 → 权重映射 / 量化 → 贴图烘焙 → 容器写入 → 白名单校验；差异在目标引擎的数据格式与「母版」形态。

## 5. 阶段 ⑥：离线校验

1. `re6-mod-assistant verify`（通用）：ZIP 结构、槽位路径、重复条目、`modinfo.ini` / `addonfor`、与母版清单 diff、Fluffy `installed.ini` 互斥冲突；
2. 路线审计：从最终 ZIP 重新解包，重做容器解析与逐条目哈希比对，确认「只有白名单条目发生变化」；模型权重 / UV / 法线 / 索引合法性；贴图与解码一致；回读（Blender 重导入、工具回读）。

## 6. 阶段 ⑦：部署

- **RE6**：`toolkit.re6.deploy`（通用，见 [`toolkit/README.md`](../toolkit/README.md)）——任意标准布局的 RE6 MOD ZIP：`status` 只读检查；`install` 首次备份原文件，之后逐个原子替换并按哈希复核，失败自动回滚；`restore` 还原到备份基线（含删除安装时新建的文件）。
- **RE4R**：由用户本人在 Fluffy Mod Manager 中启用 / 停用（同角色底模互斥、addon 排在主包之后），对照 `installed.ini` 与游戏目录文件回读。

## 7. 实现进度

| 能力 | 状态 | 位置 |
|---|---|---|
| 体检 / 规划 / 骨映射 / `verify` | ✅ 已实现、已测试 | `re6-mod-assistant/` |
| 通用 PMX 源导出 | ✅ 已实现（Blender 内运行） | `toolkit/re6/source_export.py` |
| 通用 RE6 部署 / 恢复 | ✅ 已实现、13 项单元测试 | `toolkit/re6/deploy.py` |
| RE6 图集 / 绑定 / 打包 / 深度审计的通用化 | 🚧 待从样例中抽象（配置驱动的 `conversion.json` 设计见 `CONVERSION_SPEC.md`） | — |
| RE4R 转换 | 🚧 样例走通到离线候选包；通用化未开始 | `examples/` + `RE4R_PIPELINE.md` |

样例（`examples/`）是这些通用模块的来源与回归基准：通用模块的每次改动都应在样例上复现同样的结果。
