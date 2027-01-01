# 转换工程配置（Conversion Profile）设计

> 状态：**设计稿**。`toolkit` 目前实现的是与配置无关的两块——`re6/source_export.py`（PMX → `source.npz/json`）
> 与 `re6/deploy.py`（部署 / 恢复）。图集、绑定、打包的通用化按本文的划分从 `examples/` 中的参考实现逐步抽象。

## 1. 目标

一个「转换工程」= 一个工程目录 + 一份配置。原则：

- **通用代码不知道任何具体模型**：材质名、骨骼分组、母版条目等模型 / 母版专属信息只能来自配置或由母版自动推导；
- **配置显式**：所有取舍（丢弃哪些材质、哪些属于披风、替换哪些母版条目）都写在配置里，可审计、可复现；
- **能自动推导的自动推导**：目标骨架角色表（`fn_id`）、母版 ARC 清单、图集贴图对应的 MRL 条目等，从母版结构推导，配置只在需要覆盖时出现；
- **每个阶段只读输入、只写工程目录**；部署单独一步。

推荐工程目录：

```
<project>/
├─ conversion.json        # 工程配置（本文 schema）
├─ source/                # 源模型与贴图（只读引用或副本）
├─ build/  reports/       # 阶段产物与审计数据（不入库）
├─ dist/                  # 候选 ZIP（不入库）
└─ backup_<name>/         # 部署备份（由 deploy 生成，不入库）
```

## 2. `conversion.json` 字段

```jsonc
{
  "schema": 1,
  "game": "re6",                        // re6 | re4r
  "name": "MyModel_Char_v0.1",          // 候选包名（ZIP 顶层目录、modinfo name）
  "source": {
    "pmx": "source/model.pmx",          // 源 PMX（单个；多 PMX 的选取规则见 assistant plan）
    "textures": "source/textures"       // 贴图目录（默认 PMX 同级 textures/）
  },
  "target": {
    "character": "sherry",              // 角色名 / 槽位（见各游戏 profile）
    "master": "path/to/master.zip",     // 母版（同角色已验收 MOD）；null = 用游戏原版
    "route": "ada51"                    // 骨架路线（re6: ada51 | custom；re4r: fluffy_re_engine）
  },
  "paths": {                            // 本机工具与游戏路径（不写死在任何通用代码里）
    "game": "D:/Steam/steamapps/common/Resident Evil 6",
    "editor": ".../re6_model_editor",   // RE6 Model Editor
    "codex": ".../codex-gui",           // codex_re6_tex_codec + RevilToolset
    "arcTool": ".../ARCtool.exe",
    "sevenZip": ".../7z.exe",
    "blender": ".../blender.exe"
  },

  // ---- 以下为各阶段策略；缺省字段走通用默认值 ----
  "atlas": {
    "resolution": 4096,                 // 正方形图集边长
    "format": "BC1",                    // 游戏贴图格式（re6: BC1/DXT1）
    "layout": "auto",                   // "auto" 自动装箱，或 { "<材质名>": [x, y, size] } 手动格子（单位：512 网格）
    "exclude": { "<材质名>": "原因" },   // 整材质不打包（如半透明玻璃罩）
    "useDiffuse": ["<材质名>"],           // 无贴图材质：用 diffuse 纯色填充
    "alias": { "<材质名>": "<材质名>" },  // 借用另一个材质的格子
    "opaque": { "<材质名>": "原因" },     // 半透明改不透明近似
    "templateTex": "auto"               // 取头部 / 格式参数的母版 .tex
  },
  "bind": {
    "preset": "reports/preset.json",    // re6-mod-assistant plan --write-preset 的输出
    "proportion": "auto",               // 按角色骨头（踝/膝/髋/肩/颈/头）自动求锚点与缩放
    "weightTransfer": [                 // 无目标物理的长链骨（披风下摆等）权重转移
      { "bones": [119, 150], "from": "spine_1", "to": "waist", "yFrom": 13.6, "ySpan": 3.0 }
    ],
    "geometricNormals": { "materials": [] },   // 需按几何面修正法线的衣料材质
    "shoulderRelax": { "materials": [], "angles": [0, 30, 56.42, 67, 80], "maxShiftCm": 0.28 },
    "submeshMaxUniqueVertices": 32767   // 双面后 ≤ 65535，按材质装箱
  },
  "package": {
    "bodyEntries": { "<arcStem>": "<entry.mod>" }, // 母版中要替换的主体 .mod（其余条目必须不变）
    "atlasTexture": "auto",             // 由主体材质 albedo 推导；或显式变体名列表
    "mrlPatch": { "material": "0x68b3d093", "source": "stock" } // 重置哪条材质块、取自原版哪份 MRL
  },
  "deploy": { "subdir": "nativePC/arc/DX9" }  // 部署脚本识别的运行时目录前缀
}
```

## 3. 通用代码 vs 工程配置的分工

| 阶段 | 通用代码负责 | 工程配置 / 母版应提供 |
|---|---|---|
| source | PMX 解析、坐标系、权重展开、材质 / 骨骼表 | 源 PMX 路径 |
| plan | 体检、骨名词典、映射预设、方案 | 目标角色 / 路线 / 母版 |
| atlas | 网格装箱、gutter、BC1 + mip、模板头 `.tex`、解码回验 | 分辨率 / 格式；丢弃、纯色、借用、不透明近似策略 |
| bind | 目标骨架角色表（`fn_id`）、preset 映射、比例锚点插值、手臂分段、头刚性、权重 top-4 量化、UV 图集映射、双面子网格装箱、序列化与校验 | `weightTransfer`、`geometricNormals`、`shoulderRelax` 等可选修正项 |
| package | ARC 解包 / 按清单重打包、逐条目哈希 diff、ZIP 布局 | 主体条目表、MRL 补丁规则（其余从母版推导） |
| verify / audit | 结构校验、清单比对、权重 / 贴图 / 回读合法性 | 验收门槛（若有额外项目专属阈值） |
| deploy | 标准布局 ZIP 的状态检查、备份、安装、恢复、回滚 | 目标目录前缀（默认 `nativePC/arc/DX9`） |

> 具体的阶段算法与验收细节见 [`RE6_PIPELINE.md`](RE6_PIPELINE.md)；已验证的参考实现放在 `examples/`，作为抽象通用模块时的对照。

## 4. 现状对照

| 配置块 | 是否被 `toolkit` 消费 |
|---|---|
| `deploy.subdir` | ✅ `toolkit.re6.deploy`（当前固定 `nativePC/arc/DX9`，尚无配置文件入口） |
| `source.pmx` | ✅ `toolkit.re6.source_export`（命令行参数 `<pmx> <out_dir>`） |
| `atlas` / `bind` / `package` | 🚧 设计中；当前实现见 `examples/` 的参考脚本 |
