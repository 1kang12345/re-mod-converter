# RE Mod Converter

> 3D model (PMX) → 《生化危机 6》/《生化危机 4：重制版》可安装 MOD 的工具链与参考管线。
> Toolkit and reference pipelines for turning a 3D model into an installable Resident Evil 6 / RE4 Remake character mod.

把外部 3D 模型（目前以模之屋 / MMD 的 **PMX + 贴图** 为主）转换成可以直接安装使用的 MOD：

- **RE6**（《生化危机 6》Steam PC / DX9）：`nativePC\arc\DX9\*.arc` 角色替换包，可手工覆盖，也可交给 Fluffy Mod Manager；
- **RE4R**（《生化危机 4：重制版》，RE Engine + Fluffy Mod Manager）：`natives/STM/...` 角色替换包（**路线仍在建设中**）。

> 本仓库只保存**流程脚本、只读体检 / 规划 / 校验工具和文档**；**不包含**任何游戏资源、模型、贴图或成品 MOD 包。

## 当前进度

| 目标 | 状态 | 说明 |
|---|---|---|
| RE6 · 华法琳 → 雪莉 | ✅ 离线审计通过（v0.2 RC2），待实机 | 29 个 ARC / 1,286 条目；替换 5 处主体 + 13 处内嵌图集 + 20 份 MRL，51 骨；ZIP 150,172,947 字节，SHA-256 `350b9f40944e7a5d41543179c3be120f1831908c4235cecf08ab91030f9f989a` |
| RE6 · 华法琳 → 里昂 | 🟡 RC1 已部署到本机，待实机 | 使用原版里昂 Usa 54 骨 / Asia 45 骨；18 个 ARC / 702 条目 / 50 项变化；ZIP SHA-256 `2779eba58d6bbdb8354874b1919db1f6392d689f633751bb14242eefc6d3de42` |
| RE4R · 华法琳 → 里昂 | 🟡 方案 + 体检 / 贴图试验阶段 | 已生成替换方案与骨名映射；正在研究 RE Engine `.mesh/.mdf2/.tex` 与 Fluffy 包结构，尚无转换脚本和候选包 |

审核报告、回读渲染图、逐项哈希等证据留在本地工程目录，未随仓库提交。

## 转换是怎么做的（一图流）

```
PMX + 贴图（Warfarin_by_CB.zip 等）
      │
      ▼  ① re6-mod-assistant  inspect / plan  只读体检 + X→Y 骨骼映射预设
      │
      ▼  ② source.py（Blender + MMD Tools）     → source.npz / source.json
      │
      ▼  ③ atlas.py（Pillow + RE6 Model Editor bc/tex + Code X 校验）→ 4096² 图集 → DXT1 .tex
      │
      ▼  ④ bind.py + shoulder.py（mod211 / model） → 新 .mod（骨架、权重、UV、双面）
      │
      ▼  ⑤ package.py（ARCtool 重打包 ARC + MRL MAT3 修正）→ 候选 ZIP
      │
      ▼  ⑥ readback.py / audit.py / measure.py → ARCtool、RevilToolset、Blender 重导入、7z、mod_assistant verify
      │
      ▼  ⑦ deploy_rc*.py → 备份 → 安装 → 校验（可 status / restore 撤销）
      │
用户亲自进游戏实机确认
```

每一步的输入输出、参数与公式见 [`docs/PIPELINE.md`](docs/PIPELINE.md)、[`docs/RE6_PIPELINE.md`](docs/RE6_PIPELINE.md)；RE4R 路线见 [`docs/RE4R_PIPELINE.md`](docs/RE4R_PIPELINE.md)。

## 仓库结构

```
.
├─ re6-mod-assistant/            # 只读 MOD 体检 / 规划 / 校验工具（Node.js ≥18，零依赖，CLI + MCP stdio server）
├─ pipelines/
│  ├─ re6/
│  │  ├─ warfarin_to_sherry_rc2/ # 华法琳 → 雪莉：参考实现（离线审计通过）
│  │  └─ warfarin_to_leon_rc1/   # 华法琳 → 里昂：参考实现（RC1 已部署，待实机）
│  └─ re4r/
│     └─ tools/                  # RE4R 探查脚本（WIP 快照）
├─ docs/
│  ├─ PIPELINE.md                # 总流程与阶段说明
│  ├─ RE6_PIPELINE.md            # RE6 路线详解（脚本、参数、校验）
│  ├─ RE4R_PIPELINE.md           # RE4R 路线现状与计划
│  └─ RE6_MOD_GUARDRAILS.md      # 防跑偏守则（开工前必读）
├─ LICENSE
└─ README.md
```

> `pipelines/` 下的脚本是**参考实现**（模型专属：材质表、骨骼序号、母版文件名都按对应转换写死），不是开箱即用的通用转换器。换模型时以 [`docs/RE6_PIPELINE.md`](docs/RE6_PIPELINE.md) 为改造清单。

## 快速开始：re6-mod-assistant

```powershell
cd re6-mod-assistant
node cli.mjs inspect --source "<模型.pmx 或 zip>" --game re6
node cli.mjs plan --game re6 --source "<模型.pmx>" --target 雪莉 --write-preset
node cli.mjs verify --candidate "<候选 ZIP>" --game auto
node --test test/assistant.test.mjs      # 8 项测试
```

MCP stdio server：`node mcp-server.mjs`（暴露 `mod_assistant` 与兼容别名 `re6_mod`，返回 `structuredContent`）。安装与全部参数见 [`re6-mod-assistant/README.md`](re6-mod-assistant/README.md)。

## 依赖的外部工具

| 工具 | 用途 |
|---|---|
| Node.js ≥ 18 | `re6-mod-assistant`（零第三方依赖） |
| Python 3 + `numpy` / `scipy` / `Pillow` / `psutil` | 转换与回读脚本 |
| Blender 4.3 + **MMD Tools** 扩展 | 读 PMX（`source.py`、`studio.py`） |
| Blender 扩展 **RE6 Model Editor 0.3.1** | `.mod` / `.tex` / `.mrl` / `.arc` 读写与校验（`core.*`、`blender.importer`） |
| Code X GUI（`codex_re6_tex_codec`、`RevilToolset`） | TEX 独立解码校验、MOD→GLB 回读 |
| FluffyQuack **ARCtool** | RE6 ARC 解包 / 按清单重打包 |
| 7-Zip | 压缩包完整性测试 |
| RE Mesh Editor / Modding Toolkit（RE4R） | RE Engine `.mesh` / `.mdf2` / `.tex` 读写（试验中） |

各工具路径与素材路径集中在每个参考实现 `common.py` 顶部，换机器时需要改。

## 许可证与声明

- 代码以 [MIT License](LICENSE) 开源。
- 游戏素材、第三方角色模型、母版 MOD 的版权归各自权利人所有；本仓库不包含它们。
- 转换 / 分发布局前请自行核对原作者借物表、母版与游戏素材的分发许可；本项目仅供本地学习与测试。
