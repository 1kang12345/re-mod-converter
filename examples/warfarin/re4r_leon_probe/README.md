# RE4R 样例工具快照（Warfarin → 里昂 · cha0）

> 2027-01-01 快照：RE4R 路线的探查与构建脚本（WIP）。它们依赖本地工程目录与上一步输出（`meta/`、`ref/`、`work/` 等），**不能开箱即用**；属于样例，不是 `toolkit` 的一部分。

## 脚本分组

| 分组 | 脚本 | 作用 |
|---|---|---|
| 参考包探查 | `inspect_shu.py`、`summarize_ref.py`、`analyze_shu_files.py`、`inspect_mod_textures.py` | 解析母版（如 Shu-Arknights / LILTOON）的 `.mesh` 骨架与子网格、包内文件去重、贴图头 |
| 材质 / 贴图探查 | `inspect_mdf_templates.py`、`diag_mdf.py`、`diag_mdf_bin.py`、`inspect_tex_headers.py`、`inspect_textures.py` | 读 `.mdf2` 材质模板与属性、`.tex` 头（版本 / 尺寸 / mip / 格式） |
| PMX 与映射 | `inspect_pmx.py`、`dump_pmx_node.mjs`、`dump_mapping.py`、`analyze_mapping.py`、`check_winding.py`、`test_import_ref.py`、`query_ref.py` | 导出干净的 PMX 节点 / 材质 / 贴图名；审核 X→Y 骨映射；检查面朝向；参考网格导入试验 |
| 贴图转换 | `prepare_textures.py`、`convert_textures.py`、`test_texconv.py` | 源 PNG →（Modding_Toolkit `texconv_native`）BC7 DDS →（RE Mesh Editor `DDSToTex`）`.tex.143221013`，`RE_TexFile` 回读 |
| 网格 / 材质构建 | `build_meshes.py`（Blender）、`build_mdfs_stage.py` | 按母版骨架模板生成 `.mesh.221108797`；生成主包 / LILTOON 两套 `.mdf2.32`、组装 Fluffy 主包 + addon 目录 |
| 回读 / 审计 / 预览 | `audit_readback.py`（Blender）、`final_zip_audit.py`、`render_previews.py`（Blender） | 最终 ZIP 回读审计、`.tex` 解码往返、按回读模型 + 解码贴图渲染预览 |
| 辅助 | `run_cli.mjs` | 调用本仓库 `re6-mod-assistant/cli.mjs` 的小包装 |

`run_cli.mjs` 与 `dump_pmx_node.mjs` 已改为相对路径引用本仓库的 `re6-mod-assistant`；其余脚本仍引用本机路径（`D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon\...`、`D:\tools\blender\portable\scripts\addons` 下的 `RE_Mesh_Editor` / `Modding_Toolkit`、`D:\re6test\warfarin\...` 等）。

路线说明、当前状态与约束见 [`../../../docs/RE4R_PIPELINE.md`](../../../docs/RE4R_PIPELINE.md)。
