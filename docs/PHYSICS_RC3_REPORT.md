# RE4R 全自动物理链（`.chain.53`）RC3 实施与验收记录

日期：2027-01-01　范围：`re-mod-converter-universal`（未改动 `re-mod-converter` 主仓库 / 游戏目录 / Fluffy 目录）

## 1. 实现

- `toolkit/re4r/chain_gen.py`
  - 纯 Python（无 Blender、无 GPL 代码）的 RE4R `.chain.53` v53 二进制解析/写出：
    112B header、176B setting、80B collision、120B group、80B node、32B link、8B link node，
    UTF-16LE NUL 字符串、16 字节对齐、MMH3-32 wide hash（`hash_wide`）。
  - **真实样本交叉验证**：对本机 Tinsley / Shu 的全部 `.chain.53` 做解析后再序列化，
    **字节级 100% 一致（byte-exact round-trip）**；并与独立解析器
    `research/Ryouka_RE4R_Study/scripts/analyze_re4r_mods.py` 逐字段/逐组交叉比对。
  - 身体碰撞笼：内置 18 胶囊身体模板（8 内层 filter=4 + 胸 1 + 骨盆环 5 + 外层腿 4 = 10 个 filter=8），
    头发 24 胶囊模板（头/颈/胸/双肩/双臂/手/双腿，filter 48/16/32）。
    按 `scale = targetHipHeight / 1.1254` 等比缩放 offset 与半径，半径下限 `0.035 m`。
  - 物理预设：`hair_short / hair_mid / hair_long` 重力 `-5.8 / -5.4 / -4.7`、`windCoef=0`；
    `skirt` 重力 `-9.5`（Capsule）、`cape` 重力 `-10.4`（Sphere）、`ornament` 重力 `-5.2`。
  - Link 规划：按链根水平极角排序；>=3 条且覆盖 >=300° 形成闭合环，否则为开口列；
    仅当相邻链根水平距离 <= 阈值（默认 `0.45 * height_factor`）时建立
    `shrink/expand` 约束（skirt 0.68/1.32、cape 0.76/1.23）。
- `toolkit/re4r/prepare.py` + `bl_write_meshes.py`
  - 自动扫描任意 PMX 中带权非人形子骨树（排除人形/手指/面部刚性权重），分叉拆分为独立线性链；
    每条链追加 0 权重 `*_End`，根骨直接挂在合法主骨（Head / Spine_0 / Spine_1 / Hip / Neck_0 / Forearm 等）下。
  - 头发链写入 `cha000_20`（`PH_20_hair_*`），裙摆/披风/装饰链写入 `cha000_00`
    （`PH_00_skirt_* / PH_00_cape_* / PH_00_orn_*`）；真实蒙皮权重保留（每顶点 ≤4、0 未加权、0 负权重、和=1）。
  - 生成 `cha000_00.chain.53`（同步 `cha002_00`、`cha003_00`）与 `cha000_20.chain.53`
    （如 master 存在 `cha003_20.chain.53` 亦同步）；打包进主 MOD。
- `toolkit/re4r/bl_build_mdfs.py`：`--liltoon-shadow pink|neutral`，pink 应用 Timeless 淡粉阴影三件套
  `(1.0,0.9104,0.9189) / (0.9623,0.9123,0.9491) / (1.0,0.7882,0.8542)`。
- `toolkit/re4r/cutscene_guard.py` + `templates/cutscene_guard_generic.lua`：
  `--cutscene-guard` 生成独立 Fluffy Addon（`modinfo addonfor=<主MOD>`），包含
  `reframework/autorun/Cutscene_Neck.lua` 与 `Cutscene_Feet.lua`。
- `toolkit/re4r/bl_audit_physics.py`：最终 ZIP 离线物理审计（独立解析器 + 内嵌骨架 + 权重）。

## 2. 双用例结果

| 指标 | 华法琳 RC3（fit_target） | TallGladiiaProxy 185cm（preserve_proportion） |
|---|---|---|
| ZIP | `dist/Warfarin_RE4R_Leon_v0.3_RC3_physics.zip` | `cases/tall_re4r_physics/dist/TallGladiiaProxy_RE4R_Leon_v0.3_RC3_physics.zip` |
| 字节 / SHA-256 | 21,855,378 / `acee3be50ab417cdce829db28ec887e0848cb204944c57ab8d9099a83e1184bb` | 21,835,656 / `48066c1790515f8d25d952ddaf0eabeda54d19479a12bb555b2460ef4c467913` |
| 链数（发/裙/披风/装饰） | 34（12 / 9 / 6 / 7） | 34（12 / 9 / 6 / 7） |
| 物理骨（模拟/End） | 167（133 / 34） | 167（133 / 34） |
| Link 数（裙/披风） | 13（8 开口列 / 5 开口列） | 13（8 / 5） |
| effective hip / `collision_scale` | 1.007871 m / **0.895567** | 1.032895 m / **0.917803**（比华法琳大 2.49%） |
| 碰撞体（body/hair） | 18 / 24，最小半径 0.0398 / 0.035（1 个 hair 胶囊触发下限） | 18 / 24，最小半径 0.0408 / 0.035（1 个触发下限） |
| 链组未解析 / Link 未解析 / 碰撞体未命中 | 0 / 0 / 0 | 0 / 0 / 0 |
| 非 End 物理骨有权重 / End 权重为 0 | 133/133 / 34/34 | 133/133 / 34/34 |
| Blender 4.3.2+RE Mesh Editor 从最终 ZIP 解包重导入 | armature 861 骨，167 物理骨全部存在；顶点组非空 133/133；`upright` | 同左 |
| 7z t / mod_assistant verify --game re4r | PASS / 通过（仅提示与已启用 Shu 冲突） | PASS / 通过 |

> 说明：华法琳与 185cm Proxy 使用同一套拓扑，故链/骨/Link 数相同；身高差异体现在碰撞笼缩放
> （Proxy 更大）。合成 160cm vs 185cm 单元测试中 `scale = 160/175 = 0.9143` vs `185/175 = 1.0571`，
> 半径/偏移严格等比，验证了按身高自适应的缩放规则。

## 3. 验证命令与产物

- 单元测试：`python -m unittest discover -s toolkit/tests -t . -v` → **33 tests OK**
  （新增 `toolkit/tests/test_re4r_physics.py` 14 项：hash、真实样本交叉解析与字节回写、
  160/185 碰撞缩放、闭合环/开口列 Link、预设、自动提取、`--physics off` 兼容、CLI 参数）。
- `--physics off` 实跑兼容性：`work/smoke_off` 产出 ZIP 无 `.chain`、无新增物理骨、154 文件 / 离线审计通过。
- 独立离线审计：`cases/{warfarin,tall}_re4r_physics/reports/physics_audit.json`（`ok: true`）。
- 最终 ZIP 解包重导入读回与渲染：
  - `cases/warfarin_re4r_physics/readback_zip/readback_report.json`，
    `compare_zip/{front,back,three_quarter}.png`
  - `cases/tall_re4r_physics/readback_zip/readback_report.json`，
    `compare_zip/{front,back,three_quarter}.png`
- `7z t` 日志：`cases/*_re4r_physics/logs/7z_test.log`；assistant 校验：`logs/verify_final.log`。

## 4. 仍需实机验证的风险点

- 未启动/操控游戏，未安装到 Fluffy；需要实机 smoke test（idle/走/跑/爬梯/过场）观察头发、裙摆、披风、
  袖饰是否有抖动、穿插、塌陷或撕裂。
- 碰撞半径按有效臀高缩放，娇小体型可能仍需微调外层骨盆环/胸胶囊半径（当前 0.8956× 下最小身体半径约 0.040 m）。
- Link 系数、重力/阻尼/弹簧参数来自 Tinsley 预设，具体服装材质的手感（尤其披风 6–8 节长链）可能需实机微调。
- Cutscene Guard 使用通用偏移/限位参数（未做逐角色 signature），首次过场需确认颈部/脚底提升幅度；
  需要 REFramework。
- 自动骨架追加改变了 `.mesh` 内嵌骨数（body/hair 各增加 167 个物理骨）；若引擎对骨数/层级有上限，
  需实机确认。angleDir 由链骨方向四元数生成，与 Tinsley 约定一致，但未在引擎内做动力学回归。
