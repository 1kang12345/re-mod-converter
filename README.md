# RE Mod Converter

> 通用 3D 模型 → 《生化危机 6》/《生化危机 4：重制版》可安装 MOD 的转换工具链。
> A general toolkit for turning 3D models into installable Resident Evil 6 / RE4 Remake character mods.

本仓库给出一条**与具体模型无关**的转换路线：输入任意 PMX（MMD）模型与贴图，指定目标游戏、角色槽位与母版/基准包，按统一流程产出可安装的 MOD 候选包，并用同一套离线校验核实「改了什么、有没有越界」。

- 模型无关：不绑定任何角色或作品；具体模型只是配置与样例。
- 游戏可扩展：RE6（MT Framework / ARC）与 RE4R（RE Engine / Fluffy Mod Manager）各有游戏 profile；新增游戏只需加 profile / 规则。
- 只读优先：体检、规划、校验全程只读；只有部署脚本会写游戏目录，且带备份、校验与回滚。

## 三层结构

| 层 | 位置 | 作用 | 状态 |
|---|---|---|---|
| 只读规划层 | `re6-mod-assistant/` | 体检 PMX / 语音 → X→Y 骨骼预映射 → 生成方案与映射预设 → 候选包离线校验（CLI + MCP stdio，零依赖） | ✅ 通用，已测试 |
| 转换执行层 | `toolkit/` + `convert.py` | 体型自适应 + 跨角色通用转换器（RE6 全 8 角色动态骨架/三档手指路由/原版 `--master-dir` 直转；RE4R `cha0..cha6` + 全自动 `.chain.53` 物理链 + 身高自适应碰撞笼 + 淡粉 LILTOON + 过场保护 Lua） | ✅ 通用，已多角色双体型验证 |
| 样例 | `examples/` | 用真实模型验证整条流程的参考实现，只作样例（见 `examples/README.md`） | 已验证 |

## 通用流程

```
任意 3D 模型（PMX + 贴图）
      │  ① 体检 / 规划 / 骨骼预映射          re6-mod-assistant（通用）
      ▼
  source（源数据导出）                       toolkit.re6.source_export（通用，Blender）
      ▼
  atlas（贴图图集 + 游戏贴图格式）            按游戏规则（见 docs/RE6_PIPELINE.md 等）
      ▼
  bind（绑定到目标骨架 + 权重映射）           按游戏规则
      ▼
  package（按母版重打包 + 白名单比对）        按游戏规则
      ▼
  verify（离线校验）                         re6-mod-assistant verify（通用）
      ▼
  deploy（部署 / 恢复）                      toolkit.re6.deploy（通用，RE6）；RE4R 由 Fluffy 管理
```

游戏差异封装在各自的 profile / 转换规则中；哪些交给通用代码、哪些由模型配置提供，见 [`docs/CONVERSION_SPEC.md`](docs/CONVERSION_SPEC.md)。

## 快速开始

### 1. 体检、规划与校验（`re6-mod-assistant`）

```powershell
cd re6-mod-assistant
node cli.mjs inspect --source "<模型.pmx 或 zip>" --game re6      # 或 --game re4r
node cli.mjs plan --game re6 --source "<模型.pmx>" --target <角色> --write-preset
node cli.mjs verify --candidate "<候选 ZIP>" --game auto
node --test test/assistant.test.mjs
```

MCP stdio server：`node mcp-server.mjs`（暴露 `mod_assistant` 与兼容别名 `re6_mod`）。

### 2. 通用转换器与模块（`convert.py` + `toolkit`）

```powershell
# 统一 CLI：任意 PMX → RE4R（自动 .chain.53 物理 + LILTOON + 可选过场保护）或 RE6（母版 ZIP 或原版 --master-dir 直转）
python convert.py --game re4r --source "<model.pmx>" --target leon   --master "<RE4R参考包.zip>" --out "<输出目录>" --physics auto --cutscene-guard
python convert.py --game re6  --source "<model.pmx>" --target leon   --master-dir "<原版DX9目录>" --out "<输出目录>"
python convert.py --game re6  --source "<model.pmx>" --target sherry --master "<RE6母版.zip>"    --out "<输出目录>" --stock-arc-dir "<原版DX9目录>"

# 单独源数据导出（Blender + MMD Tools）：任意 PMX → source.npz / source.json
blender -b --python-exit-code 1 -P toolkit/re6/source_export.py -- "<model.pmx>" "<out_dir>"

# 通用 RE6 部署 / 恢复：任意 <Top>/nativePC/arc/DX9/*.arc 结构的 MOD ZIP
python -m toolkit.re6.deploy "<mod.zip>" status  --game "<RE6 游戏根目录>"
python -m toolkit.re6.deploy "<mod.zip>" install --game "<RE6 游戏根目录>"
python -m toolkit.re6.deploy "<mod.zip>" restore --game "<RE6 游戏根目录>"

# 运行 toolkit 全部单元测试（deploy + universal）
python -m unittest discover -s toolkit/tests -t . -v
```

> `install` / `restore` 是唯一会写入游戏目录的命令（`--game` 也可用环境变量 `RE6_GAME_DIR`）；会拒绝在游戏 / 管理器运行时操作，首次安装自动备份原文件，装后逐个哈希校验，失败自动回滚。

## 仓库结构

```
.
├─ convert.py                  # 统一通用转换 CLI（RE6 / RE4R，体型自适应）
├─ re6-mod-assistant/          # 只读体检 / 规划 / 骨骼预映射 / 离线校验（Node.js ≥18，零依赖）
│                                CLI + MCP stdio server + DSH 宿主薄包装
├─ toolkit/                    # 通用转换执行层
│  ├─ common/                  #   体型自适应骨架引擎（adaptive_rig）、源解析、通用 IO
│  ├─ re6/                     #   跨角色通用 RE6 管线（全 8 角色动态 fn_id / 三档手指路由 / --master-dir 原版直转 / MaxRects 图集 / deploy）
│  ├─ re4r/                    #   跨角色通用 RE4R 管线（cha0..cha6 / 30指骨 / UV 修正 / 自动 .chain.53 物理链 / Cutscene Guard / LILTOON）
│  └─ tests/                   #   unittest（部署 + 通用引擎 + RE4R 物理 + 跨角色路由共 59 项）
├─ docs/
│  ├─ PIPELINE.md              # 通用流程、各阶段输入输出与原则
│  ├─ CONVERSION_SPEC.md       # 转换工程配置（conversion profile）设计
│  ├─ RE6_PIPELINE.md          # RE6（MT Framework / ARC）路线
│  ├─ RE4R_PIPELINE.md         # RE4R（RE Engine / Fluffy）路线
│  ├─ UV_BUG_ANALYSIS.md       # RE4R UV 翻转 Bug 根因与回归测试说明
│  ├─ PHYSICS_RC3_REPORT.md    # RE4R 全自动 .chain.53 物理链与过场保护验收说明
│  └─ RE6_MOD_GUARDRAILS.md    # RE6 MOD 制作守则（范围控制与验收门槛）
├─ examples/                   # 真实模型样例（仅作验证，不是工具本体）
├─ LICENSE
└─ README.md
```

## 文档

| 文档 | 内容 |
|---|---|
| [`docs/PIPELINE.md`](docs/PIPELINE.md) | 通用流程总览：阶段、输入输出、原则 |
| [`docs/CONVERSION_SPEC.md`](docs/CONVERSION_SPEC.md) | 一个转换工程由哪些配置描述；通用代码与模型配置的分工 |
| [`docs/RE6_PIPELINE.md`](docs/RE6_PIPELINE.md) | RE6 路线：ARC / `.mod` / `.tex` / 51 骨体系与通用化进度 |
| [`docs/RE4R_PIPELINE.md`](docs/RE4R_PIPELINE.md) | RE4R 路线：RE Engine `.mesh/.mdf2/.tex` + Fluffy 包结构 |
| [`docs/RE6_MOD_GUARDRAILS.md`](docs/RE6_MOD_GUARDRAILS.md) | RE6 MOD 制作守则 |
| [`examples/README.md`](examples/README.md) | 样例说明 |

## 依赖的外部工具

| 工具 | 用途 |
|---|---|
| Node.js ≥ 18 | `re6-mod-assistant`（无第三方依赖） |
| Python 3 + `numpy` / `scipy` / `Pillow` / `psutil` | `toolkit` 与转换脚本（`psutil` 仅用于进程检查，可选） |
| Blender 4.3 + **MMD Tools** | 读 PMX（`source_export.py` 等） |
| Blender 扩展 **RE6 Model Editor** | RE6 `.mod` / `.tex` / `.mrl` / `.arc` 读写与校验 |
| Code X GUI（`codex_re6_tex_codec`、`RevilToolset`） | RE6 TEX 独立解码校验、MOD→GLB 回读 |
| FluffyQuack **ARCtool** | RE6 ARC 解包 / 按清单重打包 |
| 7-Zip | 压缩包完整性测试 |
| RE Mesh Editor / Modding Toolkit | RE4R `.mesh` / `.mdf2` / `.tex` 读写 |

工具与素材路径集中在各转换工程自己的配置里，换机器时按实际环境修改。

## 许可证与声明

- 代码以 [MIT License](LICENSE) 开源。
- 游戏素材、第三方角色模型、母版 MOD 的版权归各自权利人所有；本仓库不包含它们。
- 转换 / 分发前请自行核对原作者借物表、母版与游戏素材的分发许可；本项目仅供本地学习与测试。
