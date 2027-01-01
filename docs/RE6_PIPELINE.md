# RE6 路线详解（PC / DX9）

> 参考实现：`pipelines/re6/warfarin_to_sherry_rc2/`（华法琳 → 雪莉，RC2，离线审计通过）
> 与 `pipelines/re6/warfarin_to_leon_rc1/`（华法琳 → 里昂，RC1，已部署本机、待实机）。
> 两者都是以 **Warfarin.pmx** 为源的参考实现，换模型时按本文的「改造清单」调整。

## 1. 路线概览

- 游戏：RE6 Steam PC / DX9，文件在 `nativePC/arc/DX9/*.arc`（`ARC\0\x07\0` 容器，内含 `.mod` 模型、`.tex` 贴图、`.mrl` 材质库）。
- 母版：同角色已验收的 MOD 或游戏原版 ARC。
  - 雪莉：29 个 ARC 的母版 ZIP（`希丽雅替换雪莉 (1).zip`，骨架 51 骨）。
  - 里昂：游戏原版 18 个 ARC（Usa 54 骨 / Asia 45 骨）。
- 工具链：Blender 4.3（MMD Tools、RE6 Model Editor 0.3.1）、Code X GUI（`codex_re6_tex_codec`、`RevilToolset`）、FluffyQuack ARCtool、7-Zip、Python 3 + `numpy` / `scipy` / `Pillow` / `psutil`。
- 通用步骤：**母版登记 → 体检规划 → 源导出 → 图集 → 几何绑定 → 打包 → 回读审计 → 部署**。

## 2. 工程目录与配置

每个参考实现的脚本放在同一目录，运行后在目录内生成 `build/`、`reports/`、`package/`、`dist/`、`readback/`、`repack/`、`work/` 等。所有路径集中在 `common.py` 顶部（换机器只改这里）：

```python
EDITOR = Path(r'D:\tools\blender\portable\extensions\user_default\re6_model_editor')  # core：arc/bc/tex/mrl/mod211/model/validate
CODEX  = Path(r'D:\tools\arctool\codex-gui')                                         # codex_re6_tex_codec、RevilToolset
GAME   = Path(r'D:\Steam\steamapps\common\Resident Evil 6\nativePC\arc\DX9')         # 游戏 ARC 目录（只读）
SRC    = Path(r'D:\re6test\warfarin\extracted\Warfarin')                              # 源 PMX 与 textures/
MASTER = Path(r'...\希丽雅替换雪莉 (1).zip')                                          # 母版 ZIP（SHA 写死在 package.py）
ARC    = Path(r'D:\tools\arctool\fluffyquack\ARCtool.exe')
REF    = .../pl0500.mod                                                               # 母版主体 MOD
OUT    = Path('build/Warfarin.mod')   # 新模型
ATLAS  = Path('build/Warfarin_BM.tex')# 新图集
NAME   = 'Warfarin_Sherry_RE6_v0.2_RC2'
ZIP    = Path('dist')/(NAME+'.zip')
```

脚本还会直接读取几个由前置步骤生成或预备的文件：

| 路径 | 来源 |
|---|---|
| `build/source.npz`、`reports/source.json` | `source.py`（Blender） |
| `reports/preset.json` | `re6-mod-assistant plan --write-preset` 导出的骨名映射 JSON |
| `build/uPl05SherryEurope/.../pl0500.mod`（`REF`） | 母版 ARC 用 ARCtool 解包后的主体 `.mod` |
| `reports/geometry.json`、`reports/materials.json` | `bind.py`、`atlas.py`（量测/审计脚本会读取） |
| `backup_before_RC1/` | RC1 部署时的原版备份（`deploy_rc1.py` / `deploy_rc2.py` 校验） |

## 3. 脚本清单

| 脚本 | 运行环境 | 输入 | 输出 |
|---|---|---|---|
| `source.py` | Blender（MMD Tools + RE6 Model Editor） | `Warfarin.pmx` | `build/source.npz`、`reports/source.json` |
| `atlas.py` | Python（Pillow + `bc` / `tex` + Code X） | `source.json`、源贴图、母版 `.tex` | `build/atlas.png`、`Warfarin_BM.dds`、`Warfarin_BM.tex`、`reports/materials.json` |
| `bind.py` | Python（`mod211` / `model` / `scipy`） | `source.npz`、`preset.json`、`REF` `.mod` | `build/Warfarin.mod`、`reports/binding.json`、`geometry.json`、`shoulder.json` |
| `shoulder.py` | `bind.py` 导入的模块 | 同上 | `relax()` 返回位移统计 |
| `package.py` | Python + ARCtool | 母版 29 个 ARC、`.mod`、`.tex` | `package/<NAME>/`、`dist/<NAME>.zip`、`reports/manifest.json` |
| `readback.py` | Python + ARCtool + RevilToolset + Blender + 7z + assistant | 候选 ZIP | `readback/`、回读日志、`verify.json`，并依次调用 `audit.py`、`measure.py` |
| `audit.py` | Python（Pillow + Code X） | 候选 ZIP、回读结果 | `reports/audit.json`、`.zip.sha256` |
| `measure.py` | Python（scipy） | RC1 与 RC2 的回读 `.mod` | `reports/comparison.json` |
| `preview.py` | Blender（RE6 Model Editor importer） | `build/*.mod` 或回读 `*.mod` | `reports/{stage,zip}_*.png`、`reports/blender.json` |
| `studio.py` | Blender Cycles | PMX / RC1 / RC2 回读 | `compare/*.png`、棚拍 `.blend`（仅展示用） |
| `deploy_rc1.py` / `deploy_rc2.py` | Python（psutil） | 候选 ZIP、游戏目录、备份 | 备份、`verified.json`、游戏目录替换 |

## 4. 分步说明（雪莉 RC2）

### 4.1 准备与体检

1. 用 `re6-mod-assistant` 登记母版并生成方案 / 骨名映射预设：
   ```powershell
   node re6-mod-assistant/cli.mjs register_master --game re6 --target 雪莉 --master "<母版ZIP>"
   node re6-mod-assistant/cli.mjs plan --game re6 --source "<Warfarin.pmx>" --target 雪莉 --write-preset
   ```
   把导出的 `*_bone_map_*.json` 复制为 `reports/preset.json`。
2. 用 ARCtool 把母版 ARC 解包到 `build/uPl05SherryEurope/` 等目录（`common.REF` 会从里面找 `pl0500.mod`）。
3. 首次部署前 `deploy_rc1.py` 会把游戏原有 29 个同名 ARC 备份到 `backup_before_RC1/nativePC/arc/DX9` 并写入 `manifest.json`。

### 4.2 `source.py` —— 源数据导出

- 用 MMD Tools 的 `pmx.load()` 读原始 PMX（断言 51,645 顶点 / 268 骨 / 24 材质）；不焊接、不导入 IK / 物理 / 法杖。
- 坐标统一为 `[1, 1, -1]`（左右镜像 + 前后翻转），法线同变换；按顶点法线自动修正面朝向。
- 权重：BDEF1 / BDEF2 / BDEF4 / SDEF / QDEF 统一展开为每顶点最多 4 个 `(bone, weight)`，归一化。
- 按材质 `vertex_count // 3` 切分三角形区间；记录每个材质名、贴图文件名、diffuse、区间 `[start, end)`、UV 包围盒、空间包围盒。
- 记录每根骨骼的位置、父索引、`hits`（加权顶点出现次数）、`mass`（权重和）。
- 输出 `reports/source.json`（materials / bones）与 `build/source.npz`（`v, n, uv, faces, ids, weights`）。

### 4.3 `atlas.py` —— 图集与 `.tex`

- 断言 24 个材质与名称表完全一致（白名单）。
- 8×8 网格、每格 512 px；`slots` 字典为每个材质分配 `(x, y, size)` 格子；贴图以 LANCZOS 缩放到 `s*512-24` 后四周补 12 px 环绕边（防止双线性采样渗色）。
- `skip = {2: glass}`：透明玻璃罩（alpha 75/255）整材质省略；`alias = {8:18, 21:18, 23:20}`：没有贴图的材质用 diffuse 纯色，或借已确认纯白的格子；材质 23（袖口）用不透明白布近似原半透明薄纱。
- 编码：`bc.build_tex(img, tex.BC1, 20, 13)` → 断言 `(4096,4096,13,'BC1')` 且字节长度与母版参考 `.tex` 相同 → `tex.to_dds()` 得 DDS → `tex.from_dds(old_tex, dds)` 沿用母版 `.tex` 头写出 `build/Warfarin_BM.tex`。
- 独立校验：`codex_re6_tex_codec.parse_texture_file` / `convert_to_dds`，断言 `DXT1` 且 `ind[128:] == dds[128:]` 载荷一致。
- 输出 `reports/materials.json`：每个材质在 4096 图集里的 `x, y, w` 区域与三角形数（`bind.py` 用它重映射 UV）。

### 4.4 `bind.py` —— 绑到母版骨架

- 读取母版 `.mod`（`mod211.Mod211.parse`，SHA 前缀 `b3f5f3f5` 校验）；断言 51 骨、皮肤材质为 `doc.materials[3] == 0x68b3d093`、参考 part 的 `(material, group, lod, lod_mask, fmt)`。
- **骨位映射**：按功能 ID（`fn_id`）把 `root / waist / spine_0 / spine_1 / neck / head` 与左右 `clavicle / upperarm / forearm / hand`、`thigh / calf / foot / toe` 定位到母版骨索引；再用 `preset.json` 的 `directMap` + `foldToAncestorMap` 把 244 根加权源骨映射过去（未命中则沿父链回溯，方法记为 `direct / fold / parent`），写 `reports/binding.json`。244 根全部有解。
- **身高/比例适配**（`body()`）：`scale = 母版左上臂高度 / 源左上臂高度`；以源模型的 地面、左足首(踝)、左ひざ(膝)、左足(髋)、左腕(上臂)、首、頭 与顶部为锚点，`np.interp` 连续插值出新的高度 `Y`、前后 `Z` 偏移与横向展宽 `X`（横向只按 `clip(x/0.54, -1, 1)` 渐进作用）。
- **头部刚性**：按 `target[:, head]` 权重把头部整体替换为 `(v - 头骨)*scale + 母版头骨`，不继承颈部的高度/前后剪切。
- **手臂分段**：左右各三段（上臂→肘、肘→腕、腕→手），`segment()` 计算源向量到目标向量的旋转 + 沿骨轴伸缩（手部只缩放），按权重混合。肩部披风顶点用**混合旋转的逆矩阵**回推，保住肩部体积（仅限披风材质、距肩 <1.85、且只受上臂支配的顶点）。
- **披风下摆**：无目标物理；把带披风链（源骨 119–150）权重的顶点按 `capemass * clip((13.6 - y)/3.0, 0, 1)` 从 `spine_1` 渐进转移到 `waist`；大腿挂件仍留在自己大腿上。
- **法线**：对衣物（材质 6/10/11/23）按几何面法线估计修正并旋转回原顶点法线，保留原平滑分裂；面部不动。
- **权重**：只取最大的 4 个骨并重新归一化；槽位量化：第 0 槽（SNORM）向下取整到 `1/32767`，第 1、2 槽（half）向下量化，四骨顶点的第 3 槽写残差（由引擎按 `1 - 前三项` 重建，避免负残差），不足四骨时第 3 槽为 0；断言权重和≈1、≥0 且丢弃权重 < 5%。
- **UV**：`uv = (uv * w + [x, y]) / 4096` 映射进图集，断言落在 [0,1]。
- **子网格与双面**：按材质分成两组（组 A = {1,13..20}，组 B = 其余），每组按唯一顶点重建索引，复制一份反向面 + 反向法线构成双面（`2k ≤ 65535`），`model.compute_tangents` 生成切线，`model.Part(...)` 继承母版 part 的材质/分组/LOD 字段。
- 序列化 `model.to_mod(doc).serialize()` → `validate.validate()` 为空 → 断言骨数 51、`lmat/amat/remap` 与母版一致 → `mod211.decode_vertices` 回读检查 → `build/Warfarin.mod`。
- 输出 `reports/geometry.json`（顶点/三角形/缩放/权重最大损失/包围盒）、`reports/shoulder.json`。

### 4.5 `shoulder.py` —— 肩部披风局部修正

`relax(v, pos, tri, target, pivots, sp, scale)` 在**绑定姿势**下只移动披风肩部顶点：

- 选区：到左右肩枢轴（`sp[22]`、`sp[58]`）距离 < 1.78 且 `y > 12.95` 的顶点；使用真实 PMX 三角形并按位置合并接缝顶点。
- 在 5 个手臂角度（0°, 30°, 56.42°, 67°, 80°，80° 权重 4）下用权重矩阵计算旋转后的姿态；目标：每个披风三角形的投影面积保持在静置面积的 `[0.56, 1.75]` 倍之间。
- `scipy.optimize.minimize`（L-BFGS-B，解析梯度），位移限制 ±0.28 cm，带 `0.32·‖x‖²` 正则，最多 95 次迭代。
- 输出最大位移（mm）、迭代次数与损失。RC2 实测：手臂下垂 56.42° 时肩部位置偏差中位数 12.83 mm → 2.66 mm；九个角度异常三角形数全部下降（如平举 360 → 197）。

### 4.6 `package.py` —— ARC 组装

- 断言母版 ZIP 的 SHA-256、母版目录 29 个 ARC 与游戏目录逐字节一致（`backup_before_RC1/manifest.json` 的 `local_game` 哈希）。
- 常量：`prefix = data/chara/pl/pl0500/model/`；主体替换表 `{uPl05SherryEurope: pl0500.mod, uPl05SherryMonitor: pl0510.mod, uPl05SherrySnow: pl0540.mod, uPl05SherryAsia: pl0520.mod, MenuJake: pl0500.mod}`；图集文件名变体 `pl0520_22_hand_bm.tex` / `pl0520_70_hand_d1_bm.tex` / `pl0520_75_hand_d2_bm.tex`。
- 对每个母版 ARC：用 ARCtool `-RE6 -pc -txt -x <arc>` 解包到 `work/<stem>/` 并读取有序清单 `<arc>.txt`；只允许以下改动：
  1. 主体 `.mod`：仅当当前文件哈希等于母版或上版候选时替换为 `build/Warfarin.mod`；
  2. 13 个贴图包里命中 `variants` 的图集 `.tex` → `build/Warfarin_BM.tex`；
  3. 匹配 `pl05[0124]0(_[0-3])?\.mrl` 的材质库：找到材质 `0x68b3d093`（皮肤/主体 MAT3）且 albedo 指向图集变体的那个材质，把它的 `block` 常量重置为**游戏原版** `uPlTex0520_i.arc` 里同变体 `mrl` 的 block（保持同长度），其余材质与贴图引用不动。
- ARCtool `-RE6 -pc -txt -v 7 -c <stem> <arc>.txt` 按原顺序重打包到 `repack/<stem>/`；`compare()` 解析新旧 ARC 表（`ARC\0\x07\0`，80 字节表项：`64s key, u32 hash, u32 csize, u32 flags, u32 offset`，zlib 解压后 sha256）逐条目比对：条目数、顺序、类型一致；**只有白名单路径允许不同，且哈希必须等于预期**。
- 16 个支撑 ARC（Head / Hand 系列）与母版逐字节相同直接拷贝；不重打包。
- 输出 `package/<NAME>/{modinfo.ini, Readme.txt, nativePC/arc/DX9/*.arc}` → `dist/<NAME>.zip`（单顶层目录），`reports/manifest.json`（每个 ARC 的条目数、改动条目哈希、母版/候选/游戏哈希）。

雪莉 RC2 结果：29 个 ARC / 1,286 个条目 / 38 项变化（5 主体 `.mod` + 13 图集 `.tex` + 20 `.mrl`）。

### 4.7 `readback.py` —— 从最终 ZIP 回读

1. 从 ZIP 中取出 29 个 ARC 到 `readback/`，逐个 ARCtool 解包并核对条目数 == 解析表条目数；
2. 取回读的 `pl0500.mod` 与 `build/Warfarin.mod` 逐字节比较；
3. `RevilToolset mod_to_gltf` 独立转 GLB；
4. Blender 两次 `preview.py`（stage 与 `--final` 回读版）并断言 `ROUNDTRIP OK`；
5. `7z t` 测试 ZIP；
6. `node <repo>/re6-mod-assistant/cli.mjs verify --game re6 --target sherry --master <MASTER> --candidate <ZIP> --json` → `reports/verify.json`；
7. 依次运行 `audit.py`、`measure.py --final`。

### 4.8 `audit.py` —— 终审

从最终 ZIP 重建全部证据，写 `reports/audit.json` 与 `dist/<NAME>.zip.sha256`：

- 29 个 ARC 的条目清单、顺序、类型、标记与母版一致；回读解包文件哈希 == ARC 条目哈希；
- 5 个主体 `.mod` 哈希相同；`validate.validate` 为空；51 骨；`lmat/amat/remap` 与母版相同；每个子网格 ≤ 65,535 顶点、权重归一化（误差 < 1e-6）、0 未加权、法线模长 0.98–1.02、UV ∈ [0,1]、双面两半顶点位置一致且法线相反；
- 13 处图集 `.tex` 为 4096×4096 DXT1 13 级 mip，Code X 解码载荷与导出的 DDS 一致；`mrl` 的 albedo / normal / mask 贴图都存在，MAT3 block 等于原版；
- `blender.json`：`mod_sha256` 一致、自定义法线存在、51 骨、无告警；`from_zip.mod` 与 `OUT` 相同；RevilToolset GLB 的骨数、顶点数、三角形数一致；stage 与回读渲染逐像素一致；`verify.json` 通过。

### 4.9 `measure.py` —— RC1 / RC2 量测对比

从回读的 `.mod` 解码顶点，与源 PMX 顶点 ID 一一对应，输出 `reports/comparison.json`：

- 面部：以头骨对齐后的源模型为基准，测最大 / P95 三维偏差（RC1 → RC2：P95 10.73 mm → 0.05 mm）；
- 肩部：在 0°~80° 共 9 个角度下测披风三角形面积异常数（<0.5 或 >2 倍源面积）与法线不一致数；56.42° 时肩部位置偏差的中位数 / P95（RC1 → RC2：12.83 → 2.66 mm、31.35 → 23.47 mm）。RC2 九组指标全部优于 RC1；
- 共同顶点的 position / normals / weights / UV 必须与 RC1 完全一致（只允许袖口材质新增），否则报错。

### 4.10 `preview.py` / `studio.py` —— 预览

- `preview.py`：固定诊断着色 + 正交机位渲染正面 / 背面 / 面部 / 侧前方 / 摆姿（旋转若干骨）；只用于打包前后逐像素回归。导入时断言 `bones==51, meshes==2`、自定义法线、共 123,980 面。
- `studio.py`：Cycles（AgX、四盏面光源、降噪、最多 32 采样）棚拍对比 PMX / RC1 / RC2，仅展示与诊断，不参与导出。

### 4.11 `deploy_rc1.py` / `deploy_rc2.py` —— 部署 / 恢复

- 无参数 = `status` 只读检查；另有 `install` / `restore`。
- 先检查 `BH6.exe` / `RE6.exe` / `Modmanager.exe` 未运行；校验 `backup_before_RC1/manifest.json` 与 `reports/manifest.json` 的 SHA-256。
- 游戏当前文件必须处于已知状态（原版 / RC1 / RC2 哈希三者之一），否则拒绝操作；安装前从 ZIP 取出要换的 ARC 到临时目录并校验哈希。
- 逐个 `os.replace` 原子替换 → 全部替换后回读校验 29/29 哈希 == 预期，写 `backup_before_RC1/install_<时间戳>/{before.json, verified.json}`；任何一步失败自动回滚。
- 只替换改动过的文件（RC2 相对 RC1 为 5 个 ARC；RC1 首次为 29 个）。

## 5. 里昂版差异（`warfarin_to_leon_rc1/`）

- **母版 = 游戏原版**：`uPl00LeonUsa/Asia`、`uPl00Head/HandLeft/HandRight/AcHeadLeon{Usa,Asia}`、`uPlTex0000_0..2`、`uPlTex0010_0..3`、`MenuLeon.arc` 共 18 个；首次运行 `common.py` 会把它们复制到 `original/` 并写 `reports/baseline.json`。
- **两套骨架**：`MODELS = {'Usa': ('pl0000', 54), 'Asia': ('pl0010', 45)}`，`python bind.py Usa` / `python bind.py Asia` 分别绑定；`MenuLeon` 用 Usa 的 `pl0000.mod`。皮肤材质用 `doc.materials.index(0x68b3d093)` 定位。
- **body() 更通用**：`landmarks = [l_foot, l_calf, l_thigh, l_upperarm, neck, head]` 从母版骨架取锚点，并增加手臂根部/衣领处的横向渐进（`arm_blend`）；无 `shoulder.py` 优化。
- **package.py**：直接以原版 ARC 为底，`tex_re` 匹配 3 类贴图 × 3 种（bm/mm/nm）：`bm` 用新图集 DDS，`mm/nm` 生成同尺寸同格式的平铺占位（nm 为中性法线 `(255,128,255,128)`）；`mesh_re` 匹配到的非主体原版网格（头、脸、手等 17 个）调用 `hide()`：保留全部骨骼/顶点/morph/材质/面数，把 `lod=0, lodMask=0` 并把三角形面积归零，使其不绘制；主体（`pl0000.mod`/`pl0010.mod`）替换为新模型。
- 结果：18 ARC / 702 条目 / 50 项变化（3 主体 + 17 隐藏 + 30 贴图）；双面后 100,542 顶点 / 120,524 三角形；Usa 54 骨 / Asia 45 骨；已安装到本机（18 个 ARC 逐字节核对），未启动游戏。
- `reopen.py`：从最终 ZIP 回读 18 ARC、RevilToolset 两个 zone 的 GLB 断言、Blender `preview.py --final <zone>` 回读渲染逐像素一致、`mod_assistant verify`。
- 恢复：`python deploy_rc1.py status` / `restore`。

## 6. 离线验收硬门槛（摘自 `RE6_MOD_GUARDRAILS.md` 与 `audit.py`）

- Code X 重导入 `bone_count=51`，无错误，显式法线正常；
- 每个有效子网格 ≤ 65,535 顶点，权重归一化，0 未加权，最多 4 骨；
- 包内 ARC 数量、`modinfo.ini`、`Readme.txt`、单顶层目录符合母版口径；
- 每个 ARC 的条目顺序、类型、标记与母版一致，改动只落在允许清单内；
- 图集 `.tex` 为 4096×4096 DXT1、13 级 mip，与导出 DDS 一致，Code X 解码一致；
- **从最终 ZIP 重新解包**重做以上检查；任何打包后改动都要重新打包、重新回读。

## 7. 已知限制（第一版范围）

- 静态蒙皮，无物理；披风下摆只转移到骨盆；头发/披风大幅度动作可能穿插。
- 手指合并到手部（51 骨 / 45 骨体系没有独立手指），无面部表情 / morph。
- 透明材质：药箱玻璃罩省略；袖口薄纱按不透明白布近似（雪莉 RC2）；里昂版对应贴图为占位。
- 不改语音、武器、佣兵服装；预录影片 / 独立事件模型可能仍是原角色。
- 仅对应本机游戏版本与指定母版；换角色、换游戏版本需重新验证。
- 参考实现的材质名、骨骼序号、母版哈希均按当前模型写死。

## 8. 后续方向（本地 RC3，进行中，未入库）

- 为雪莉拆出 8 个独立手部 ARC（17 骨手部骨架，重写关节以对齐 Warfarin 自己的指节）；
- 独立手部图集、法线贴图，以及图集亮度上限（防游戏内 Bloom 过曝）；
- 上述内容仍在本地迭代，未完成审计前不进仓库。
