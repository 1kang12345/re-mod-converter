# toolkit · 通用转换执行层

与具体模型无关的转换模块。游戏 / 模型专属的参数放在转换工程配置里（设计见 [`../docs/CONVERSION_SPEC.md`](../docs/CONVERSION_SPEC.md)）。

## 已实现模块

### 统一入口 `convert.py` 与 `common/adaptive_rig.py` — 体型自适应通用引擎

彻底去掉角色硬编码（不写死骨序号、高度表或材质名），基于 `re6-mod-assistant` 输出的语义骨名映射实时测量任意 PMX 关节坐标与比例：

- **体型策略**：`--proportion fit_target`（贴合目标骨骼防动作穿模，头部强制独立等比刚体防锥子脸）与 `--proportion preserve_proportion`（保留高挑/娇小源体型腿身比与头身比）；
- **按顶点权重自动分件**：自动按手指/手掌权重拆出 RE6 独立 17 骨手部、按头/眼/发/体拆出 RE4R 三网格；自动识别半透明材质并支持 `--translucent name=skip|opaque|keep`。

### `re6/` — 跨角色通用 RE6 管线

- `re6/source_export.py`：Blender + MMD Tools 通用 PMX 导出（`source.npz` / `source.json`）；
- `re6/master.py`：无 51 骨 / `0x68B3D093` 硬编码，同时支持第三方母版 ZIP 与 `--master-dir` 原版游戏 ARC 目录直转；按 `(boneCount, fn_ids, active_mat, hand_mode)` 自动分组并动态探测活跃材质与贴图槽；
- `re6/atlas.py`：MaxRects 动态矩形装箱到 4096×4096 DXT1 图集（12 px wrap gutter + 保色相高光压限至 232 防 Bloom 过曝 + 标准中性平法线 `G=128, A=128` + Code X 独立解码验证）；
- `re6/bind.py`：按目标 `.mod` 真实 `fn_id` 动态绑定（辅助骨有则分权、无则安全折叠），支持三档手指路由（`body_fingers` / `separate_17bone_hands` / `wrist_fold`），头部锚点按目标是否提供 `face_center` 自动对齐，彻底消除 RE6 缩脖子问题；
- `re6/package.py` / `re6/readback.py` / `re6/pipeline.py`：按骨架组分别写回对应 ARC、原版基准自动隐藏未替换支撑包、MRL 原版常量回写、解包回读与审计；
- `re6/deploy.py`：通用 RE6 安全部署 / 恢复。

### `re4r/` — 跨角色通用 RE4R 管线（自动 `.chain.53` 物理 + LILTOON + 过场保护 + Fluffy）

- `re4r/slots.py`：统一 `leon / ashley / luis / ada / krauser / hunk / wesker`（`cha0..cha6`）槽位与路径解析；
- `re4r/chain_gen.py`：纯 Python `.chain.53` 二进制解析与写出器（16 字节对齐、MMH3-32 wide hash、按 `targetHipHeight / 1.1254` 等比缩放 18 身体 + 24 头发胶囊碰撞笼、头发/裙摆/披风预设与相邻防撕裂 Link）；
- `re4r/prepare.py` / `bl_write_meshes.py`：30 根手指骨 1:1 直映 + 自动提取 PMX 头发/裙摆/披风次级物理骨链并追加 0 权重 `*_End` 嵌入 `.mesh` 骨架；按 RE Engine V 向下约定写入 UV（内置回读断言，详见 [`../docs/UV_BUG_ANALYSIS.md`](../docs/UV_BUG_ANALYSIS.md)）；
- `re4r/bl_convert_textures.py` / `bl_build_mdfs.py`：按策略处理半透明 alpha 后转 BC7 `.tex.143221013`，自动构建基础 PBR 与 `LIL_Toon_RE4`（支持 `--liltoon-shadow pink|neutral` 防脏阴影预设）两套 `.mdf2.32`；
- `re4r/cutscene_guard.py` / `package.py` / `bl_audit_physics.py` / `render_readback.py` / `pipeline.py`：Fluffy 三合一打包（主包 + LILTOON + 可选 Cutscene Guard 防拉脖/防陷地 Lua）、物理链交叉审计、Blender 回读与 Cycles 预览渲染。

### `re6/source_export.py` 独立用法

在 Blender（带 MMD Tools 扩展）内运行，读取任意 PMX 2.0/2.1：

```powershell
blender -b --python-exit-code 1 -P toolkit/re6/source_export.py -- "<model.pmx>" "<out_dir>"
```

输出到 `<out_dir>`：

- `source.npz`：`v, n, uv, faces, ids, weights`（坐标 `[x, y, -z]`、面朝向按顶点法线修正、每顶点最多 4 骨的权重并归一化）
- `source.json`：模型名 / 注释、`materials[]`（贴图文件名、diffuse、双面标记、三角区间、UV / 空间包围盒）、`bones[]`（父索引、位置、加权命中数与权重和）

### `re6/deploy.py` — 通用 RE6 部署 / 恢复

适用于任意 `<Top>/nativePC/arc/DX9/*.arc` 布局的 RE6 MOD ZIP（Fluffy 或手工安装均可）：

```powershell
python -m toolkit.re6.deploy "<mod.zip>" status  --game "<RE6 游戏根目录>"
python -m toolkit.re6.deploy "<mod.zip>" install --game "<RE6 游戏根目录>"
python -m toolkit.re6.deploy "<mod.zip>" restore --game "<RE6 游戏根目录>"
# 可选：--backup <目录>（默认 <zip 所在目录>/backup_<zip 名>）、--json、RE6_GAME_DIR 环境变量
```

- `status`：只读；报告每个运行时文件与「包」「备份基线」「其它」的匹配数（备份不存在时只区分包 / 其它），并列出正在运行的游戏 / 管理器进程。
- `install`：拒绝在 `BH6.exe / RE6.exe / Modmanager.exe` 运行时操作；首次自动把被替换的原文件复制到备份目录并写入 `manifest.json`；只允许当前文件处于已知状态（原版基线 / 上次安装的版本 / 本包），否则拒绝；暂存并逐个 `os.replace`，装完逐个哈希复核，任一步失败自动回滚。
- `restore`：校验备份完整性后把原文件放回（安装时新建的文件会被删除），同样有状态检查、校验与回滚。
- 日志：`<backup>/runs/<时间>_{install,restore}/{before,verified}.json`。

`psutil` 可用时用它检查进程，否则在 Windows 上回退到 `tasklist`。

## 测试

```powershell
# 仓库根目录运行
python -m unittest discover -s toolkit/tests -t .
```

`tests/test_re6_deploy.py`（13 项）、`tests/test_universal.py`（20 项）、`tests/test_re4r_physics.py`（14 项）、`tests/test_re6_multichar.py`（12 项）共 59 项自动化测试；缺失本地游戏/模型夹具时集成项自动 skip，其余单元测试自包含。
