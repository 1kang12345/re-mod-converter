# 样例：Warfarin → 雪莉 / 里昂

> **这是一个样例。** 用真实模型（模之屋 `Warfarin_by_CB.zip` 中的 `Warfarin.pmx` + 贴图）把通用流程走通，用来验证与回归；工具本身不依赖这个模型。
> 角色来自《明日方舟》／鹰角网络；PMX 内的标准骨骼与刚体注记 by Kinsama。仓库只保留脚本，**不含**模型、贴图、游戏素材或成品包。

## 目录

| 目录 | 路线 · 目标 | 要点 | 状态 |
|---|---|---|---|
| `re6_sherry_rc2/` | RE6 · 雪莉（Asia / Europe / Monitor / Snow + MenuJake） | **已验收 MOD 母版 ZIP**（29 ARC，51 骨）；4096² 图集 BC1；披风权重渐进转移 + 肩部松弛优化；MAT3 块取自原版；20 份 MRL 重置 | RC2 离线审计通过，未安装、未进游戏 |
| `re6_leon_rc1/` | RE6 · 里昂（Usa / Asia + MenuLeon） | **游戏原版 18 ARC** 作母版（Usa 54 骨 / Asia 45 骨）；隐藏原版分离网格（头 / 脸 / 手）；`mm`/`nm` 用占位贴图 | RC1 已部署本机（18 ARC 已核对），待实机 |
| `re4r_leon_probe/` | RE4R · 里昂（`cha0`） | RE Mesh Editor / Modding Toolkit 探查 + `.mesh` / `.mdf2` / `.tex` 构建与回读脚本；主包 + LILTOON addon | 构建出 RC1 离线候选包（脚本为 WIP 快照，依赖本地工程目录） |

## 运行顺序（RE6 · 雪莉 RC2）

```powershell
# 0. 准备：register_master → plan --write-preset → 导出 reports/preset.json；
#    ARCtool 解包母版到 build/uPl05SherryEurope/ 等目录（common.py 的 REF 从这里找 pl0500.mod）
# 1. Blender 内运行 source.py（→ build/source.npz + reports/source.json）
blender -b --python-exit-code 1 -P source.py
# 2. 图集与 .tex（→ build/atlas.png、Warfarin_BM.dds、Warfarin_BM.tex、reports/materials.json）
python atlas.py
# 3. 绑定（→ build/Warfarin.mod、reports/binding.json、geometry.json、shoulder.json）
python bind.py
# 4. 打包（ARCtool 重打包 → dist/<NAME>.zip、reports/manifest.json）
python package.py
# 5. 从最终 ZIP 回读 + 审计 + 量测（内部调用 audit.py、measure.py）
python readback.py
# 6. 部署 / 恢复（唯一会写游戏目录的脚本；无参数 = status）
python deploy_rc2.py status
python deploy_rc2.py install
python deploy_rc2.py restore
```

`readback.py` 里的 `mod_assistant verify` 调用指向本仓库的 `re6-mod-assistant/cli.mjs`。
`source.py` 的通用版本见 [`toolkit/re6/source_export.py`](../../toolkit/re6/source_export.py)（输出逐字段一致），部署的通用版本见 [`toolkit/re6/deploy.py`](../../toolkit/re6/deploy.py)。

## 运行顺序（RE6 · 里昂 RC1）

`re6_leon_rc1/` 没有 `source.py` / `atlas.py`：它复用雪莉工程已生成的 `source.npz` / `source.json` / `Warfarin_BM.tex` 等（`common.py` 首次运行时会复制并校验哈希）。

```powershell
python common.py            # 首次：复制原版 18 个 ARC → original/，解包 → work/，写 reports/baseline.json
python bind.py Usa
python bind.py Asia
python package.py
python reopen.py
python deploy_rc1.py status
python deploy_rc1.py install
```

## 换模型时要改什么

这些脚本是**模型专属的参考实现**，不是通用转换器。换新模型时按 `docs/RE6_PIPELINE.md` 与 `docs/CONVERSION_SPEC.md` 重新确定：

- `common.py`：本机路径、源目录、母版、`NAME` / `ZIP`；
- `source.py`：断言数（通用版 `toolkit/re6/source_export.py` 已去掉）；
- `atlas.py`：材质名称表、`slots` 格子分配、`skip` / `alias`、贴图处理；
- `bind.py`：源骨骼锚点、披风 / 挂件骨骼区间与权重转移规则；
- `package.py`：目标 ARC 清单、主体 `.mod` 条目、图集变体名、MRL 变体匹配；
- `audit.py` / `measure.py`：哈希、条目数、阈值等断言。
