# toolkit · 通用转换执行层

与具体模型无关的转换模块。游戏 / 模型专属的参数放在转换工程配置里（设计见 [`../docs/CONVERSION_SPEC.md`](../docs/CONVERSION_SPEC.md)）。

## 已实现模块

### `re6/source_export.py` — 通用 PMX 源数据导出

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

`tests/test_re6_deploy.py` 用临时目录构造假游戏目录 + 假 MOD ZIP，覆盖：ZIP 解析与拒绝、状态分类、安装 / 幂等 / 恢复、跨版本切换、新建文件回滚删除、未知状态拒绝、进程运行拒绝、替换失败回滚、CLI JSON 输出（共 13 项）。

## 规划中（从样例抽象）

| 模块 | 对应样例参考实现 | 说明 |
|---|---|---|
| `re6/atlas.py` | `examples/warfarin/re6_sherry_rc2/atlas.py` | 图集装箱、材质策略、BC1 + mip + 模板头 `.tex` |
| `re6/bind.py` | `examples/warfarin/re6_sherry_rc2/bind.py`、`shoulder.py`；`re6_leon_rc1/bind.py` | 角色骨表、比例适配、权重映射 / 量化、子网格双面、`weightTransfer` 等 |
| `re6/package.py` | `examples/warfarin/*/package.py` | ARCtool 重打包、白名单哈希比对、ZIP |
| `re6/audit.py` | `examples/warfarin/re6_sherry_rc2/audit.py` | 深度回读审计 |
| `re4r/*` | `examples/warfarin/re4r_leon_probe/` | `.mesh` / `.mdf2` / `.tex` 生成与回读 |
