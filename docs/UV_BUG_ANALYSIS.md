# RE4R RC1 UV / 贴图上下翻转 Bug 诊断与修复记录

## 1. 现象（`Warfarin_RE4R_Leon\compare\`）
- `front.png` / `face_detail.png`：披风、药箱（FirstAidKit “BLOOD”）、帽子纹理上下颠倒；
  脸部 `Face.png` 的睫毛/眼下十字纹暗纹被投到头顶（被头发遮住），看起来“十字纹消失”，
  而 3D 发饰十字仍在脸侧，掩盖了翻转。
- `hand_fingers_detail.png`：前臂袖口（`sleeve.png`，RGBA 白块 alpha≈128 / 黑底 alpha=0）
  未处理透明度，直接不透明渲染成黑白大块，且因 V 翻转采到错误区域，看起来像灰色贴图错槽。

## 2. 代码证据链

| 环节 | 代码 | 行为 |
|---|---|---|
| 源 UV | `source_export.py` | PMX 的 UV 原样输出（MMD/PMX 与 DirectX 一样 V 向下，v=0 在贴图顶部）。实测眼睛材质 3D 高度与 UV-v 相关系数 −0.92；Chin v≈0.856，Forehead v≈0.374。 |
| 引擎文件约定 | `RE_Mesh_Editor/modules/mesh/re_mesh_parse.py: ReadUVBuffer` | `uvArray[1::2] *= -1; uvArray[1::2] += 1` → `v_list = 1 - v_file`。故 `.mesh` 文件本身是 V 向下。 |
| Blender 约定 | 同上 + `blender_re_mesh.py: importMesh` | 把 `ParsedREMesh.uvList` 直接赋给 Blender UV layer（Blender UV v=0 在底部）→ `uvList` 是 V 向上。 |
| 写回文件 | `RE_Mesh_Editor/modules/mesh/file_re_mesh.py: WriteToUVBuffer` | `uvArray[1::2] *= -1; uvArray[1::2] += 1` → `v_file = 1 - v_list`。 |
| RC1 错误 | `Warfarin_RE4R_Leon/tools/build_meshes.py`（及 `build_mdfs_stage.py` 同目录版本） | `UVl = uv[vids]` 直接把 PMX V 向下 UV 放进 `sub.uvList`（V 向上约定）→ `writeREMesh` 写入文件时再翻一次：`v_file = 1 - v_pmx`（翻转）。 |
| 回读双翻 | `ParsedREMesh.ParseREMesh` → `ReadUVBuffer` | 回读 `v_list = 1 - v_file = v_pmx`，Blender 将 V 向下值当 V 向上用 → 离线渲染同样上下颠倒，掩盖了文件级错误。 |

实测 RC1 产物（`work/installed_sim/.../cha000_20.mesh`）解析后的 `uvList` 与 `source.npz` 的 `uv` 相同
（最近邻值匹配：hair 6975/8931、face 2106/2414 命中，而 1-v 仅 111/10 命中），确认 `.mesh` 文件里是翻转后的 V。
进一步把 `Face.png` 用 Blender 约定（行 = (1-v)·H）采样 RC1 回读 blend：命中的 6 个暗纹循环全在
头部顶端 `z=1.573`（模型 bbox z 最高 1.574），即十字纹/睫毛被翻到头顶——与任务描述的现象一致。

## 3. 修复（`toolkit/re4r/`）
1. `bl_write_meshes.py`：`uv_internal = np.c_[UV[:,0], 1.0 - UV[:,1]]` 写入 `SubMesh.uvList`；
   `WriteToUVBuffer` 恢复 `v_file = UV[:,1] = v_pmx`（V 向下，与引擎一致）。
2. 切线用文件约定的 UV（`[u, v_pmx]`）计算。
3. 写盘后立刻 `readREMesh + ParseREMesh` 回读断言：
   - `max |uv_readback - (1 - v_pmx)| < 3e-4`（fp16 量化误差），即 `file_v == pmx_v`；
   - 每个 kind 的 `mesh_build_report.json → uv_convention[*].file_v_equals_pmx_v = true`。
4. 脸部贴图暗纹回归（`prepare.py` + Blender 回读 `render_readback.py` 双重检查）：
   - 正确约定：17 个暗纹顶点，高区占比 0.0，平均高度 46%；
   - 翻转约定对照：100% 落在 >85% 头顶区（复现 RC1 症状）。
5. 半透明：`_texinfo` 自动检测 RGBA alpha（<250 占比 >1%），提供 `skip / opaque / keep`；
   `opaque` 用每材质启发式背景做 alpha 合成（`sleeve`→纯白；`First aid kit`→白底黑线稿）。
   生成的 PNG 立即按策略合成后再送 `texconv`，从源头消除黑白块错槽。

## 4. 修复后验证
- RC2 预览 `compare/warfarin_re4r_rc2_front.png`、`warfarin_re4r_rc2_face.png`、`warfarin_re4r_rc2_hands.png`：
  帽子/红披风/三层白袖口/药箱 BLOOD/眼下十字纹/红色虹膜与眼白全部端正。
- 回读（RE Mesh Editor+Cycles）：`uv_upright_check.status = upright`（37 个暗纹循环平均高度 46%，高区 0%）。
- TallGladiiaProxy 用例同一套代码同样通过（回归断言对任意输入生效）。
