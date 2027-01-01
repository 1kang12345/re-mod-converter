# RE4R 路线（RE Engine + Fluffy Mod Manager）

> 目标：把任意 PMX 模型转换为《生化危机 4：重制版》的角色替换 MOD（Fluffy Mod Manager 安装）。
> 状态：样例已走到**离线候选包**（见 `examples/warfarin/re4r_leon_probe/` 的最新工具快照）；通用化尚未开始。
> RE4R 与 RE6 是两套完全不同的引擎与包格式，**不能**套用 RE6 的 ARC / MAT3 / 51 骨路线。

## 1. 路线概览

- **游戏**：RE4R（RE Engine）+ Fluffy Mod Manager。
- **槽位**：`cha0..cha6`（角色目录 `natives/STM/_Chainsaw/Character/ch/chaN/`）。
- **包结构**（Fluffy 标准目录；主包 + 可选 addon）：

  ```
  <ModName>/
  ├─ modinfo.ini                       # name / version / description / author / category
  ├─ natives/STM/_Chainsaw/Character/ch/cha0/cha000/
  │     ├─ <part>/cha000_<part>.mesh.<版本>    # 网格 + 骨架 + 权重（如 .221108797）
  │     ├─ <part>/cha000_<part>.mdf2.<版本>    # 材质定义（shader / 贴图槽 / 参数）
  │     ├─ *.tex.<版本>                        # 贴图（如 .143221013）
  │     ├─ *.mmtr.<版本>                       # 可选：自定义 master material
  │     ├─ *.chain.<版本>                      # 可选：物理 / 布料链
  │     └─ cha000.skeleton.<版本>              # 可选：骨架
  └─ reframework/autorun/*.lua          # 可选：REFramework 脚本
  ```
  addon 用 `modinfo.ini` 的 `addonfor=<主 MOD 的 name>` 关联，覆盖主包同路径文件，必须在主包之后启用；同一角色的替换 MOD 互斥。
- **工具**：RE Mesh Editor（`modules.mesh.file_re_mesh` / `modules.mdf.file_re_mdf` / `modules.tex.file_re_tex` / `DDSToTex`）、Modding Toolkit（`core.texconv_native` 转 DDS、骨骼映射参考）、Blender 4.3、Fluffy Mod Manager。

## 2. 通用阶段与做法

### 2.1 体检与规划【通用 ✅】

```powershell
node re6-mod-assistant/cli.mjs inspect --source "<model.pmx>" --game re4r
node re6-mod-assistant/cli.mjs plan --game re4r --source "<model.pmx>" --target <角色> --write-preset
```

- RE4R 骨架（RE Engine Humanoid Skeleton；上限 120 骨，每顶点 ≤ 8 骨，手指骨可直映）由 `re4r` profile 提供；
- `plan --write-preset` 导出骨映射预设（`directMap` / `foldToAncestorMap`）；检查必需核心骨是否命中、未知加权骨是否为 0；
- 方案需先确认任务合同：槽位、母版 / 基准包、贴图格式、材质白名单（半透明材质逐个决定保留 / 转不透明 / 丢弃）、是否包含 `.chain` / REFramework 脚本。

### 2.2 参考包逆向（母版）

- 选一个已验收的同角色 MOD（本机已安装的里昂替换包即可，如带 LILTOON addon 的包）解压到 `ref/`（只读）；
- 解析其 `.mesh.<版本>`：骨架（骨名、层级、绑定姿势）、子网格与材质槽、每顶点权重与影响数；
- 解析其 `.mdf2.<版本>`：每个部件（本体 / 脸 / 头发等）的材质模板、shader（`.mmtr`）、贴图槽与参数；
- 记录 `.mesh` / `.mdf2` / `.tex` 的版本后缀、`.chain`、`.skeleton`、`reframework` 脚本等附属资源；母版只提供**模板与结构**，不继承角色专属外观修正。

### 2.3 源模型与骨架映射

- 源 PMX 走 `toolkit/re6/source_export.py`（同一套 `source.npz/json` 通用格式）；
- 用 `preset.json` 把 244 根加权骨等映射到 RE Engine 骨架：核心骨直映，手指骨直映到真实指骨（若目标有），无独立目标的次级 / 链骨折叠到祖先（`Head` / `Spine_1` / 躯干等）；
- 权重：每顶点 ≤ 4 骨（写入 8 槽缓冲）、归一化、0 未加权、0 负权重；
- 比例：取母版绑定姿势（T-pose）的骨架关节，把 A-pose 源模型按肩 / 肘 / 腕分段抬平并缩放；头部按脸包围盒中心独立刚体放置。

### 2.4 生成 `.mesh` / `.mdf2` / `.tex`

- **网格**：在母版 `.mesh` 的骨架上重建顶点 / 法线 / UV / 权重 / 面，按材质拆子网格，写出 `.mesh.<版本>` 并用 RE Mesh Editor 回读校验；
- **材质**：克隆母版对应部件的 `.mdf2` 模板，重写材质名与贴图槽路径（常用 `BaseDielectricMap` 等绑定到本模型贴图；位置 / 法线 / 遮罩等按模板保留）；addon 可另写一份使用自定义 `.mmtr` 的 `.mdf2`；
- **贴图**：源 PNG（无贴图的材质用纯色占位图）→（texconv）BC7 DDS →（`DDSToTex`）`.tex.<版本>`；逐张回读为 DDS / PNG 验证；
- 清理母版残留的其它角色引用与文件名。

### 2.5 打包与校验

- 按 Fluffy 结构写出主包（+ 可选 addon）的 `modinfo.ini`、`natives/STM/...`、`reframework/autorun/*.lua` 等，打成 ZIP（主包与 addon 各一个顶层目录）；
- `node re6-mod-assistant/cli.mjs verify --source <zip> --game re4r --json`：结构、槽位路径、`modinfo.ini` / `addonfor`、与已启用 MOD 的 `installed.ini` 冲突审计；
- 独立审计：`7z t`、运行时文件统计、`installed.ini` 与 ZIP 路径重算冲突、回读 Blender 渲染预览（仅验证几何 / UV / 贴图）；
- **实机**由用户本人在 Fluffy 中启用（先主包后 addon）、核对 `installed.ini` 与游戏目录后再进游戏确认。

## 3. 当前状态（样例验证）

| 能力 | 状态 | 说明 |
|---|---|---|
| `inspect` / `plan` / `verify`（re4r profile） | ✅ | `re6-mod-assistant` |
| 参考包逆向工具（`.mesh` / `.mdf2` / `.tex` 探查） | ✅ 样例工具 | `examples/warfarin/re4r_leon_probe/` |
| `.tex` 转换（PNG → BC7 DDS → `.tex`） | ✅ 样例工具 | 同上（`convert_textures.py` / `test_texconv.py`） |
| `.mesh` / `.mdf2` 生成与回读 | ✅ 样例工具 | 同上（`build_meshes.py` / `build_mdfs_stage.py` / `render_previews.py` / `audit_readback.py`） |
| 离线候选包（主包 + LILTOON addon） | ✅ 样例产出（待实机） | 详见样例目录与本地构建报告 |
| 通用化（`toolkit/re4r/`） | 🚧 未开始 | — |

## 4. 风险与约束

- RE Engine 的 `.mesh` / `.mdf2` / `.tex` 版本后缀与内部结构随游戏版本变化，必须用与当前游戏版本匹配的工具导出 / 回读。
- 母版只继承通用架构、骨架、材质模板与打包校验方法，不继承母版角色专属修正。
- 同一角色替换 MOD 互斥；启用新包前先停用其它同角色底模及其 addon；不要删除用户的 MOD 压缩包、存档或 REFramework。
- 物理 `.chain` 与布料变形需要按本模型拓扑重建，不能直接套用母版角色的链；无 `.chain` 时为静态蒙皮。
- 反射 / 卡通着色（LILTOON 等）依赖游戏的 REFramework 脚本与 `.mmtr` 模板，离线渲染不能代表游戏内效果。
