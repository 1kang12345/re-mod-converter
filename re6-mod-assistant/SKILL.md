---
name: re6-mod-assistant
description: Use when the user wants to inspect or convert a 模之屋/MMD model (PMX/dir/zip/rar/7z) or voice pack into a Resident Evil 6 (生化危机6) or Resident Evil 4 Remake (生化危机4重制版) mod, verify a mod archive, register a local master package, or generate an X->Y bone mapping preset. Calls the mod_assistant (or legacy re6_mod) MCP tool or bundled CLI.
---

# 多游戏 MOD 体检、规划与校验助手（mod_assistant / re6_mod）

帮助用户在《生化危机 6》(RE6)、《生化危机 4：重制版》(RE4R) 或自定义游戏 Profile 中，完成源模型/语音的深度体检、X→Y 骨名预映射、任务方案生成与候选包离线校验。所有操作均为只读分析，不改模型、不打包、不安装、不启动游戏。

## 常用动作

| 需求 | MCP 参数 |
|---|---|
| 只读深度体检 PMX（不写方案） | `{"action":"inspect","game":"re6","source":"<pmx/目录/zip/rar/7z>"}` |
| 生成替换方案 + 骨名映射 JSON | `{"action":"plan","game":"re6","source":"<源>","target":"雪莉","writePreset":true}` |
| 生成 RE4R 替换方案 | `{"action":"plan","game":"re4r","source":"<源>","target":"里昂","writePreset":true}` |
| 离线校验成品/候选包（含冲突审计） | `{"action":"verify","candidate":"<zip/rar/7z/目录>","game":"auto"}` |
| 登记本地已验收母版 | `{"action":"register_master","game":"re6","target":"雪莉","master":"<母版路径>"}` |
| 查看游戏列表与已登记母版 | `{"action":"masters"}` |
| 刷新案例索引 / 查看规格总览 | `{"action":"scan","game":"re6"}` / `{"action":"knowledge","game":"re4r"}` |

## 拿到结果后怎么做

1. 如实转告状态（`待确认合同` 或全部 `blockedReasons`）、体检关键指标（姿态、缺失贴图、超限/半透明材质、骨骼预映射覆盖率与未知加权骨）、以及完整方案/映射 JSON 路径。
2. 若 RE6 方案因缺少母版受阻：提示用户用 `register_master` 登记本地已验收母版，或在 `plan` 时直接传 `master` 路径；不要编造槽位。
3. 合同确认前不要写转换代码、不建工程、不动游戏文件；打包完成后调用 `verify` 做离线结构与冲突复核。
