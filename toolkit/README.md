# toolkit · 通用转换执行层

与具体模型无关的转换模块。游戏 / 模型专属的参数放在转换工程配置里（设计见 [`../docs/CONVERSION_SPEC.md`](../docs/CONVERSION_SPEC.md)）。

## 已实现模块

### 统一入口 `convert.py` 与 `common/adaptive_rig.py` — 体型自适应通用引擎

彻底去掉角色硬编码（不写死骨序号、高度表或材质名），基于 `re6-mod-assistant` 输出的语义骨名映射实时测量任意 PMX 关节坐标与比例：

- **体型策略**：`--proportion fit_target`（贴合目标骨骼防动作穿模，头部强制独立等比刚体防锥子脸）与 `--proportion preserve_proportion`（保留高挑/娇小源体型腿身比与头身比）；
- **按顶点权重自动分件**：自动按手指/手掌权重拆出 RE6 独立 17 骨手部、按头/眼/发/体拆出 RE4R 三网格；自动识别半透明材质并支持 `--translucent name=skip|opaque|keep`。

### `re6/` — 通用 RE6 管线

- `re6/source_export.py`：Blender + MMD Tools 通用 PMX 导出（`source.npz` / `source.json`）；
- `re6/atlas.py`：MaxRects 动态矩形装箱到 4096×4096 DXT1 图集（12 px wrap gutter + 保色相高光压限至 232 防 Bloom 过曝 + 标准中性平法线 `G=128, A=128` + Code X 独立解码验证）；
- `re6/bind.py`：通用 51 骨主体绑定（自动分配 27 根扭转/胸/后摆/发链辅助骨）+ 独立 17 骨左右手自动拆出与 38 指骨映射；
- `re6/master.py` / `re6/package.py` / `re6/readback.py` / `re6/pipeline.py`：母版 ZIP 驱动的 29 ARC 白名单重打包、MRL 原版常量回写、解包回读与审计；
- `re6/deploy.py`：通用 RE6 安全部署 / 恢复。

### `re4r/` — 通用 RE4R 管线（静态蒙皮 + LILTOON + Fluffy）

- `re4r/prepare.py` / `bl_write_meshes.py`：30 根手指骨 1:1 直映，按 RE Engine V 向下约定写入 UV（内置回读断言，彻底修复早期 V 轴翻转 Bug，详见 [`../docs/UV_BUG_ANALYSIS.md`](../docs/UV_BUG_ANALYSIS.md)）；
- `re4r/bl_convert_textures.py` / `bl_build_mdfs.py`：按策略处理半透明 alpha 后转 BC7 `.tex.143221013`，自动构建基础 PBR 与 `LIL_Toon_RE4` 两套 `.mdf2.32`；
- `re4r/package.py` / `render_readback.py` / `pipeline.py`：Fluffy 主包 + LILTOON addon 打包、Blender 回读校验与 Cycles 预览渲染。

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

`tests/test_re6_deploy.py` 覆盖部署/回滚/进程拦截逻辑（13 项）；`tests/test_universal.py` 覆盖语义映射、体型自适应、MaxRects 图集装箱与中性法线、RE4R UV 朝向回归、CLI 入口等（19 项，缺失本地模型夹具时集成项自动 skip，其余自包含）。

## 下一步规划

| 模块 | 说明 |
|---|---|
| `re4r/chain_gen.py` | 自动从任意 PMX 提取头发/裙摆/披风子链骨，生成 `.chain.53`（含按身高缩放的标准身体/头发胶囊碰撞体与裙摆闭环 Link） |
| `re4r/cutscene_guard` | 通用过场防拉脖 / 防陷地 REFramework Lua 模板自动生成 |
