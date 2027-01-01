# 多游戏 MOD 体检、规划与校验助手（mod-assistant v2.0 / 兼容 re6_mod）

从原 RE6 专用静态方案脚本重构升级为**数据驱动、零第三方依赖、多游戏可扩展**的 MOD 资产体检、X→Y 骨骼预映射、规划与离线包预校验工具（支持 CLI + MCP stdio server + DSH 宿主薄包装）。

- **内置游戏 Profile**：
  - `re6`（《生化危机 6》 / MT Framework）：8 角色槽位（`uPl00..07`）、可选 `ada51` / `custom` 路线、语音 `uPlVoice00..07_veng.arc` 体检与方案；
  - `re4r`（《生化危机 4：重制版》 / RE Engine + Fluffy Mod Manager）：7 角色槽位（`cha0..cha6`）、RE Engine 骨架（含手指骨映射）、Fluffy `modinfo.ini`/`addonfor`、REFramework 脚本与实时 `installed.ini` 互斥冲突检测；
  - **自定义扩展**：在 `<dataDir>/profiles/*.json` 放入 JSON 即可接入更多游戏，无需修改核心代码。
- **彻底剥离原作者个人硬编码数据**：不再写死私人磁盘路径或固定作品名单；改由本地母版注册表（`<dataDir>/masters.json`）+ 宽容扫描器 + 显式 `--master` 三级解析。
- **安全边界**：始终保持只读——不改模型、不打包、不安装、不启动或操控游戏。

## 核心能力（7 个动作）

| 动作 | 用途 | 是否有磁盘写副作用 |
|---|---|---|
| `inspect` | 只读深度体检 PMX（姿态 A/T-pose 夹角、包围盒、未加权/权重分布、各材质双面 65,535 顶点数预警、半透明/描边材质、缺失贴图、X→Y 骨骼预映射与未知加权骨清单）或语音 WAV 头/时长/事件初分类 | 无 |
| `plan` | 基于真实体检结果与动态母版生成定制方案 Markdown（可选 `--write-preset` 导出 X→Y 骨名预映射 JSON；`--dry-run` 仅预览不落盘） | 写 `plans\`（`dryRun` 无） |
| `verify` | 离线校验成品/候选压缩包（`.zip`/`.rar`/`.7z`/目录）：结构、槽位、重复条目、`modinfo.ini`/`addonfor`、与母版文件清单 diff、RE4R Fluffy `installed.ini` 互斥冲突审计 | 无 |
| `register_master` | 登记本地已验收母版包到 `<dataDir>/masters.json`（自动计算 SHA-256 与文件统计，设为该角色默认母版） | 写 `masters.json` |
| `masters` | 列出所有可用游戏 Profile 及已登记本地母版 | 无 |
| `knowledge` | 输出指定游戏（或单角色）的客观规格、可选路线与本地样例总览报告 | 写 `knowledge\` |
| `scan` | 宽容扫描案例目录（支持根目录单 MOD 包、`.zip`/`.rar`/`.7z`、智能跳过聚合包、关联 `deliverables\` 验收证据） | 写 `cache\` |

## 目录结构

```
re6-mod-assistant\
├─ package.json            v2.0.0，零依赖，含 `npm test`
├─ cli.mjs                 命令行入口（7 个动作 + 位置参数兼容）
├─ mcp-server.mjs          MCP stdio server（暴露 `mod_assistant` + 兼容别名 `re6_mod`，返回文本 + structuredContent）
├─ dsh-host\index.js       DSH 宿主薄包装（直接委托 `lib/tool.js`，无重复代码）
├─ lib\
│  ├─ tool.js              共享工具内核与配置解析
│  ├─ archive.js / zip.js  只读 ZIP + 自动 7-Zip（.rar/.7z/ZIP64）兜底
│  ├─ pmx.js               深度 PMX 2.0/2.1 解析器（骨骼/权重/姿态/包围盒/精确材质唯一顶点数/贴图）
│  ├─ wav.js               轻量 WAV RIFF 头解析（仅读前 64 KiB）与语音事件分类
│  ├─ bone-mapper.js       多语言 X→Y 骨名语义映射与 JSON 预设生成（借鉴 CATS / Modding-Toolkit）
│  ├─ profiles\            游戏配置包（re6.js / re4r.js / index.js + 自定义 JSON 加载器）
│  ├─ registry.js          本地母版注册表（masters.json）与三级解析
│  ├─ scanner.js / examples.js  宽容多游戏扫描器与按游戏指纹缓存
│  ├─ verifier.js          多游戏离线包预校验器（含 RE4R installed.ini 冲突审计）
│  ├─ planner.js           差异化方案生成器与无副作用 inspectSource
│  ├─ report.js            干净的多游戏经验总览与聚焦报告
│  └─ knowledge.js         向后兼容导出层（派生自 profiles/re6.js）
└─ test\assistant.test.mjs Node 内置自动化测试套件（unit + e2e + MCP + 真实样本烟测）
```

## 快速上手（CLI 示例）

```powershell
# 1. 只读体检 PMX（支持 .pmx / 目录 / .zip / .rar / .7z）
node cli.mjs inspect --source "D:\re6test\warfarin\Warfarin_by_CB.zip" --game re6
node cli.mjs inspect --source "D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx" --game re4r

# 2. 登记本地 RE6 母版（仅需登记一次）
node cli.mjs register_master --game re6 --target 雪莉 --master "%USERPROFILE%\RE6ModAssistant\examples\新收集\希丽雅替换雪莉 (1).zip"

# 3. 生成定制方案 + 导出 X->Y 骨名映射 JSON 预设（供下游 Blender 脚本消费）
node cli.mjs plan --game re6 --source "D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx" --target 雪莉 --write-preset
node cli.mjs plan --game re4r --source "D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx" --target 里昂 --write-preset

# 4. 离线校验成品包（自动识别游戏与角色，支持 .rar/.7z 与 RE4R 实时冲突审计）
node cli.mjs verify --candidate "%USERPROFILE%\RE6ModAssistant\examples\新收集\希丽雅替换雪莉 (1).zip"
node cli.mjs verify --candidate "D:\Games\生化危机mod\Games\RE4R\Mods\Timeless Nascence - Classic and Aentro v1.8.0.rar" --installed-ini "D:\Games\生化危机mod\Games\RE4R\installed.ini"

# 5. 运行自动化测试
npm test
```

## 环境变量与配置

优先级：显式参数 > 环境变量 > `config.json` > 自动探测默认值。

- `MOD_ASSISTANT_DATA_DIR` / `RE6_MOD_DATA_DIR` / `DSH_RE6_DATA_DIR`：数据根目录（默认 `%USERPROFILE%\RE6ModAssistant`）
- `MOD_ASSISTANT_GAME_DIR` / `RE6_MOD_GAME_DIR` / `RE4R_MOD_GAME_DIR`：游戏根目录（自动探测 `D:\Steam\...` 与 `C:\Program Files (x86)\Steam\...`）
- `MOD_ASSISTANT_7Z_PATH` / `RE6_MOD_7Z_PATH` / `SEVEN_ZIP_PATH`：`7z.exe` 路径（自动探测 `D:\tools\7zip\7z.exe`、Program Files 和 `PATH`）
- `RE4R_FLUFFY_INSTALLED_INI`：RE4R Fluffy `installed.ini` 路径
