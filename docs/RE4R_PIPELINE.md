# RE4R 路线：现状与计划

> 状态（2027-01-01）：**方案与体检 / 贴图试验阶段**。尚无转换脚本、无候选包、未改动游戏。
> RE4R 与 RE6 是两套完全不同的引擎与包格式（RE Engine / Fluffy vs MT Framework / ARC），**不能**沿用 RE6 的 51 骨 / MAT3 / ARC 路线。

## 1. 目标路线

- 游戏：《生化危机 4：重制版》（RE Engine）+ **Fluffy Mod Manager**。
- 目标角色与槽位：里昂（Leon，`cha0`）；槽位范围 `cha0..cha6`。
- 路线：RE Engine Native Mesh + Fluffy Mod Manager（RE-Mesh-Editor 路线）。
- 包结构（以母版 `Shu-Arknights` 为例）：
  ```
  <ModName>/
  ├─ modinfo.ini                       # name / version / description / author / category；addon 另写 addonfor=<主MOD name>
  ├─ natives/STM/_Chainsaw/Character/ch/cha0/cha000/{00,10,11,12,13,20,...}/
  │     ├─ cha000_00.mesh.<版本后缀>   # 网格 + 骨架 + 权重
  │     ├─ cha000_00.mdf2.<版本后缀>   # 材质定义（shader / 贴图槽 / 参数）
  │     └─ *.tex.<版本后缀>            # 贴图
  ├─ natives/STM/_Chainsaw/MasterMaterial/...   # 可选：自定义 master material
  └─ reframework/autorun/*.lua          # 可选：REFramework 脚本（如 LILTOON addon）
  ```
  同一角色替换 MOD 之间互斥；addon 由 `addonfor=<主 MOD 的 name>` 关联，按路径覆盖主 MOD，必须在主 MOD 之后启用。

## 2. 已完成的工作

### 2.1 方案与体检（`re6-mod-assistant`）

用 `re6-mod-assistant` 对 Warfarin.pmx 做 `inspect` + `plan --game re4r --target 里昂 --write-preset`：

- 源模型：Warfarin.pmx —— 51,645 顶点 / 62,026 三角 / 24 材质 / 268 骨（真实加权 244）/ 20 贴图；A-pose（双臂平均下垂约 56.4°）。
- RE4R 骨架（RE Engine Humanoid Skeleton，上限 120 骨，每顶点 ≤ 8 骨，手指骨支持直映）映射汇总：
  - 核心直映 **86** 根（含 30 根手指骨）· 手指折叠 0 · 次级/物理/饰品骨 157 · IK/辅助骨 23 · 未知加权骨 **0**；
  - 加权骨直接命中 29.9%，含父链折叠综合可解 **100.0%**；顶点-骨权重对直接命中 48.0%，综合可解 100.0%；
  - 19 根必需核心骨 19/19 命中。
- 生成物（本地）：`meta/assistant_plan.md`（合同草案，状态「待确认合同」）、`meta/warfarin_to_re4r_bone_map.json`（directMap / foldToAncestorMap）。
- 方案要点：确认槽位与母版；以游戏原生 `.mesh/.mdf2/.tex/.chain` 为基准；不伪造版本后缀、不自创二进制格式；不把 RE6 的 ARC/MAT3 路线套进来；第一版不默认追加 morph / 物理 / REFramework 逻辑。

### 2.2 母版与源模型探查（`pipelines/re4r/tools/` 快照）

| 脚本 | 探查内容 |
|---|---|
| `inspect_shu.py`、`summarize_ref.py`、`inspect_mdf_templates.py`、`inspect_tex_headers.py`、`inspect_textures.py`、`inspect_mod_textures.py`、`analyze_shu_files.py` | 解析 RE4R 参考包（Shu-Arknights / LILTOON）的 `.mesh` 骨架与网格、`.mdf2` 材质模板与属性、`.tex` 头（版本 / 尺寸 / mip / 格式）、包内文件去重 |
| `inspect_pmx.py`、`dump_pmx_node.mjs`、`dump_mapping.py`、`analyze_mapping.py`、`check_winding.py`、`test_import_ref.py`、`query_ref.py` | 清理并导出 PMX 节点 / 材质 / 贴图名、核对 X→Y 骨映射覆盖率、检查面朝向与参考 `.mesh` 导入 |
| `prepare_textures.py`、`test_texconv.py`、`convert_textures.py` | 贴图试验：源 PNG →（Modding_Toolkit `texconv_native`）BC7 DDS →（RE Mesh Editor `DDSToTex` / `RE_TexFile`）`.tex.143221013`，并用 `RE_TexFile` 回读校验 |

使用的 RE4R 侧工具（本机安装）：
- `RE_Mesh_Editor`（`RE_Mesh_Editor.modules.mesh / .mdf / .tex`）：读 `.mesh.<ver>`、`.mdf2.<ver>`、`.tex.<ver>`，`DDSToTex` 写 RE Engine 贴图；
- `Modding_Toolkit`（`core.texconv_native` 等）：texconv 转 DDS；
- 参考包来自本机 Fluffy `Mods` 目录（Shu-Arknights、Shu-Arknights (LILTOON) 等）。

## 3. 尚未完成 / 下一步

1. **确认任务合同**：目标槽位 `cha0`、母版/基准包、贴图格式（BC7 等）、材质模板与白名单（半透明材质逐个决定保留 / 转不透明 / 丢弃）。
2. **网格转换**：PMX 网格 + 权重 → RE Engine `.mesh.<版本>`（骨架 120 骨上限、每顶点 ≤ 8 骨、每子网格 ≤ 65,535 顶点、权重归一化、0 未加权）；面朝向 / 切线 / UV / 双面按参考 `.mesh` 口径。
3. **材质与贴图**：按参考 `.mdf2` 模板生成 `.mdf2.<版本>`，绑定 `.tex`；贴图编码写入器已初步打通（`.tex.143221013`），还需验证游戏内效果。
4. **打包与校验**：Fluffy 单顶层目录 ZIP（`modinfo.ini` + `natives/STM/...`），用 `mod_assistant verify` 做结构检查；是否包含 `.chain` / REFramework 脚本需在合同中单列。
5. **离线验收门槛**（方案中已写明）：文件头与版本后缀符合当前 RE4R 与工具导出、可被 RE Mesh Editor 回读；骨数 ≤ 120、每顶点 ≤ 8 骨；每个子网格 ≤ 65,535 顶点；所有 `.tex` 路径存在；不与其它同角色底模冲突（`installed.ini` 审计）。
6. **实机**：由用户本人通过 Fluffy 启用、核对 `installed.ini` 与游戏目录，再进游戏验证。

## 4. 风险与约束

- RE Engine 的 `.mesh` / `.mdf2` / `.tex` 版本后缀与内部结构随游戏版本变化，必须用与当前游戏版本匹配的工具导出 / 回读。
- 母版里只继承通用架构、骨架、材质模板与打包校验方法；**不继承**母版角色专属的外观修正。
- 同一角色的替换 MOD 互斥：启用新包前先停用其它里昂底模及其 addon。
- `tools/` 是 2027-01-01 的 WIP 快照：脚本内引用了本地工程目录（`D:\Documents\Warfarin_RE4R_Leon\...`）与上一步输出文件，**不是**可直接运行的完整管线。
