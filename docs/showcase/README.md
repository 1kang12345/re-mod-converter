# 效果展示 · Showcase

本目录收录 **RE Mod Converter** 的展示素材：原始 MMD（PMX）模型、转换后的 Blender 回读渲染、以及进入游戏后的实机画面，并附带可直接用于视频封面 / 展示页的 16:9 展示板。

> **版权与用途说明**：截图中出现的游戏画面、角色与模型版权归各自原作者 / 发行商所有，仅用于展示本工具的转换效果；相关模型与成品 MOD 不随本仓库分发。实机截图均由作者在本地测试时截取或提供，未做 AI 合成或后期伪装；个别裁剪仅去除窗口标题栏与桌面边缘。

---

## 展示板（1920 × 1080）

| 文件 | 用途 | 内容 |
|---|---|---|
| [`promo_title.jpg`](promo_title.jpg) | B 站封面 / 片头标题页 | 以 Claude 大小姐 RE4R 实机画面为背景，主标题「把 MMD 模型送进生化危机」 |
| [`promo_fullchain.jpg`](promo_fullchain.jpg) | 全流程证明 | 同一份 Warfarin PMX：原始 MMD 模型 → RE6 成品渲染 → RE6 实机 → RE4R 成品渲染，下方附 5 步流水线条 |
| [`promo_re4r_cast.jpg`](promo_re4r_cast.jpg) | RE4R 角色合集 | 归溟幽灵鲨 / Claude 大小姐 / 史尔特尔：Blender 回读渲染 vs 实机画面对照 |
| [`promo_pipeline.jpg`](promo_pipeline.jpg) | 技术总览 / 讲解页 | 5 阶段流水线、最终实机成品与关键数字（72 + 9 测试、2 个后端、44 保护骨、4096² 图集） |

![全流程展示板](promo_fullchain.jpg)

---

## 全流程对照：Warfarin（华法琳）

同一份 `Warfarin.pmx` 输入，可分别输出 RE6（MT Framework）与 RE4R（RE Engine）两套引擎的角色替换 MOD。

| 阶段 | 文件 | 说明 |
|---|---|---|
| ① 原始 MMD 模型 | [`source_mmd_warfarin.jpg`](source_mmd_warfarin.jpg) | PMX 通过 MMD Tools 直接导入 Blender 后的渲染（960×1250），未做任何修改 |
| ② RE6 转换成品（渲染） | [`re6_warfarin_render.jpg`](re6_warfarin_render.jpg) | Warfarin → 雪莉：Blender 回读 `.mod` + 图集后的渲染（1360×1768 → 1231×1600） |
| ③ RE6 实机画面 | [`re6_warfarin_ingame.jpg`](re6_warfarin_ingame.jpg) | Warfarin → 里昂：游戏内实机瞄准画面（裁剪掉窗口标题栏） |
| ④ RE6 过场特写 | [`re6_warfarin_cutscene.jpg`](re6_warfarin_cutscene.jpg)、[`re6_warfarin_cutscene_fire.jpg`](re6_warfarin_cutscene_fire.jpg) | 过场动画中的两个特写机位（火焰光照下的脸部与红领） |
| ⑤ RE6 转换成品（3/4 视角） | [`re6_leon_warfarin_render.jpg`](re6_leon_warfarin_render.jpg) | Warfarin → 里昂（RE6 Asia 骨架）转换后的 Blender 回读渲染 |
| ⑥ RE4R 转换成品（渲染） | [`re4r_warfarin_render.jpg`](re4r_warfarin_render.jpg) | 同一份 PMX → RE4R 里昂：自适应绑定 + LIL_TOON 材质渲染 |

---

## RE4R 实机角色

### 归溟幽灵鲨（RE4R → 里昂）

- 数据：88,842 顶点 / 523 骨 / 37.4° A-pose；44 根保护骨；35 条自动物理链；44 个材质去重为 7 张贴图，候选包 149.1 MB → 42.5 MB。
- 实机画面：石墙火把前举枪、以及实验室场景（与艾什莉同框）。

| Blender 回读渲染 | 实机（石墙火把） | 实机（实验室） |
|---|---|---|
| ![幽灵鲨渲染](re4r_specter_render.jpg) | ![幽灵鲨实机](re4r_specter_ingame.jpg) | ![幽灵鲨实机](re4r_specter_ingame_ashley.jpg) |

### Claude 大小姐（RE4R → 里昂）

- 数据：75,474 顶点 / 103,317 三角 / 849 骨（730 加权）/ 11 材质 / 8 贴图；长裙物理链在 RC3–RC4 迭代中重做。
- 实机画面：黄昏石桥场景，手持投掷物。该截图为作者提供。

| Blender 回读渲染 | 脸部细节 | 屈指测试 | 实机画面 |
|---|---|---|---|
| ![Claude 渲染](re4r_claude_render.jpg) | ![Claude 脸部](re4r_claude_face.jpg) | ![Claude 屈指](re4r_claude_pose.jpg) | ![Claude 实机](re4r_claude_ingame.jpg) |

### 史尔特尔：缤纷奇境（RE4R → 里昂）

- 数据：298,418 顶点 / 660 骨 / 53.3° 大角度 A-pose 压力测试；超大材质自动分块（`bblack` 8.3 万顶点拆 2 块、`mmd_clo` 17.6 万顶点拆 3 块）；38 条自动物理链；44 根保护骨回读误差 `2.22e-16`。
- 实机画面：奔跑中的长发与裙摆动态。

| Blender 回读渲染 | 实机画面 |
|---|---|
| ![史尔特尔渲染](re4r_surtr_render.jpg) | ![史尔特尔实机](re4r_surtr_ingame_run.jpg) |

---

## 图片文件清单

| 文件 | 来源 |
|---|---|
| `source_mmd_warfarin.jpg` | 样例工程 `projects/Warfarin_RE6_Sherry/quality_rc2/compare/pmx_match.png`（原始 PMX 渲染） |
| `re6_warfarin_render.jpg` | 样例工程 `projects/Warfarin_RE6_Sherry/quality_rc2/compare/rc2_full.png` |
| `re6_warfarin_ingame.jpg` | 本地实机截图（裁剪标题栏） |
| `re6_warfarin_cutscene.jpg`、`re6_warfarin_cutscene_fire.jpg` | 本地实机过场截图（裁剪标题栏） |
| `re6_leon_warfarin_render.jpg` | 样例工程 `projects/Warfarin_RE6_Leon/reports/zip_Asia_angle.png` |
| `re4r_warfarin_render.jpg` | `cases/warfarin_re4r_rc7/compare/three_quarter.png` |
| `re4r_specter_*.jpg` | `cases/specter_unchained_re4r_rc1/compare/` 回读渲染与本地实机截图 |
| `re4r_surtr_*.jpg` | `cases/surtr_summer_re4r_rc1/compare/` 回读渲染与本地实机截图 |
| `re4r_claude_*.jpg` | `projects/Claude_RE4R_Leon/build_rc2/compare/` 回读渲染；`re4r_claude_ingame.jpg` 为作者提供的实机画面 |
| `promo_*.jpg` | 由上述图片通过 Pillow 排版生成的 1920×1080 展示板 |

---

## B 站视频分镜建议（约 75 秒）

| 时间 | 画面素材 | 字幕 / 旁白要点 |
|---|---|---|
| 0–5 s | `promo_title.jpg` | 「把 MMD 模型送进生化危机」——一句点题：通用 PMX → RE4R / RE6 角色替换工具链 |
| 5–15 s | `source_mmd_warfarin.jpg` + `re4r_claude_render.jpg` | 问题：MMD 模型骨架 / 身高 / 贴图 / 材质各不相同，手工改一个角色要反复试错 |
| 15–35 s | `promo_pipeline.jpg` | 五步流程：只读体检 → 自适应绑定 → 后端写出 → 回读审计 → 交付；突出「模型无关」与「可复现」 |
| 35–50 s | `promo_fullchain.jpg`、`re6_warfarin_cutscene.jpg` | 同一份 PMX，两套引擎：RE6 与 RE4R 都能跑；展示实机瞄准 / 过场画面 |
| 50–68 s | `promo_re4r_cast.jpg`、`re4r_claude_ingame.jpg` | 三个高难度角色实机合集：幽灵鲨、Claude 大小姐、史尔特尔 |
| 68–75 s | 仓库 README / `python convert.py` 命令 | 开源地址与一行命令，提示更多细节见 README 与 `docs/showcase/` |

> 需要 4K / 更高分辨率截图时，可使用原始渲染 PNG 与实机截图重新导出；本目录中的 JPG 已压缩到适合 GitHub 页面与视频预览的体积。
