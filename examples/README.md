# 样例（examples）

这里的工程是**用真实模型验证通用流程**的参考实现——它们属于样例，不是工具本体，也不代表工具只支持这一个模型。

- `re6-mod-assistant` 与 `toolkit` 在抽象通用模块、做回归时，以这些样例为对照基准；
- 样例脚本中的路径（游戏目录、工具、源模型、母版）是编写时的本机路径，换机器 / 换模型需要按实际修改；
- 仓库**不包含**模型、贴图、游戏素材或成品 MOD 包，只保留脚本与说明。

| 样例 | 路线 · 目标 | 状态（离线） |
|---|---|---|
| [`warfarin/re6_sherry_rc2/`](warfarin/README.md) | RE6 · 雪莉 | RC2 候选包，离线审计通过 |
| [`warfarin/re6_leon_rc1/`](warfarin/README.md) | RE6 · 里昂 | RC1 候选包，已部署本机，待实机 |
| [`warfarin/re4r_leon_probe/`](warfarin/README.md) | RE4R · 里昂 | 探查 + 构建脚本快照（WIP）；对应 RC1 离线候选包 |

样例详情见 [`warfarin/README.md`](warfarin/README.md)。
