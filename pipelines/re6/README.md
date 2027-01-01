# RE6 参考管线

两个参考实现都从 `Warfarin.pmx`（模之屋 `Warfarin_by_CB.zip`）出发，脚本是**模型专属**的：

| 目录 | 目标 | 母版 | 状态 |
|---|---|---|---|
| `warfarin_to_sherry_rc2/` | 雪莉（Asia / Europe / Monitor / Snow + MenuJake） | 母版 ZIP「希丽雅替换雪莉 (1).zip」的 29 个 ARC，51 骨 | RC2 离线审计通过，未安装、未进游戏 |
| `warfarin_to_leon_rc1/` | 里昂（Usa / Asia + MenuLeon） | 游戏原版 18 个 ARC（Usa 54 骨 / Asia 45 骨） | RC1 已部署本机（18 个 ARC 已核对），待实机 |

完整流程、参数与审计明细见 [`../../docs/RE6_PIPELINE.md`](../../docs/RE6_PIPELINE.md)；工作守则见 [`../../docs/RE6_MOD_GUARDRAILS.md`](../../docs/RE6_MOD_GUARDRAILS.md)。

## 运行顺序（雪莉 RC2）

```powershell
# 0. 准备：登记母版 → plan --write-preset → 导出 reports/preset.json；ARCtool 解包母版到 build/uPl05SherryEurope/
# 1. Blender 里运行 source.py
blender -b --python-exit-code 1 -P source.py
# 2. 图集与 .tex
python atlas.py
# 3. 绑定（生成 build/Warfarin.mod）
python bind.py
# 4. 打包（ARCtool 重打包 → dist/<NAME>.zip）
python package.py
# 5. 从最终 ZIP 回读 + 审计 + 测量（内部会调用 audit.py 与 measure.py）
python readback.py
# 6. 部署 / 恢复（唯一会写入游戏目录的脚本；无参数 = status）
python deploy_rc2.py status
python deploy_rc2.py install
python deploy_rc2.py restore
```

`readback.py` 里的 `mod_assistant verify` 调用指向本仓库的 `re6-mod-assistant/cli.mjs`。

## 运行顺序（里昂 RC1）

`warfarin_to_leon_rc1/` 没有 `source.py` / `atlas.py`：它复用雪莉工程已生成的 `source.npz` / `source.json` / `Warfarin_BM.tex` 等（`common.py` 首次运行时会复制并校验哈希）。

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

这些脚本不是通用转换器；换一个新模型时至少要按 `docs/RE6_PIPELINE.md` 重新确定：

- `common.py` 顶部的本机路径、源目录、母版、`NAME` / `ZIP`；
- `source.py` 的顶点 / 骨骼 / 材质断言数；
- `atlas.py` 的材质名称表、`slots` 格子分配、`skip` / `alias`、贴图处理；
- `bind.py` 的源骨骼锚点索引、披风 / 挂件骨骼区间与权重转移规则；
- `package.py` 的目标 ARC 清单、主体 `.mod` 所在条目的文件名与路径、图集变体名、MRL 变体匹配；
- `audit.py` / `measure.py` 的哈希、条目数、断言阈值。

## 注意

- 脚本里的素材目录（如 `D:\re6test\warfarin\extracted\Warfarin`）、游戏目录、母版 ZIP 路径都是本机路径示例，运行时按实际环境修改。
- 仓库**不含**任何游戏资源、模型、贴图、母版或成品 ZIP。
