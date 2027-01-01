# RE4R 探查工具（WIP 快照）

> 2027-01-01 快照：RE4R 路线处于**方案 + 体检 + 贴图试验**阶段，尚无转换脚本与候选包。

`tools/` 里是围绕 Warfarin → 里昂（`cha0`）方案写的一次性探查脚本，用来摸清 RE Engine 资源格式和参考 MOD 结构：

| 脚本 | 作用 |
|---|---|
| `inspect_shu.py`、`summarize_ref.py`、`analyze_shu_files.py` | 解析参考包（Shu-Arknights / LILTOON）的 `.mesh` 骨架、`.mdf2` 材质与包内文件 |
| `inspect_mdf_templates.py`、`inspect_tex_headers.py`、`inspect_textures.py`、`inspect_mod_textures.py` | 读取 `.mdf2` 材质模板、RE Engine `.tex` 头与贴图属性 |
| `inspect_pmx.py`、`dump_pmx_node.mjs`、`dump_mapping.py`、`analyze_mapping.py`、`check_winding.py`、`test_import_ref.py`、`query_ref.py` | 导出干净的 PMX 节点/材质/贴图名、审核 X→Y 骨映射、检查面朝向与参考网格导入 |
| `prepare_textures.py`、`test_texconv.py`、`convert_textures.py` | 贴图管线试验：PNG →（Modding_Toolkit texconv）BC7 DDS →（RE Mesh Editor `DDSToTex`）`.tex.<版本>` |
| `run_cli.mjs` | 调用本仓库 `re6-mod-assistant/cli.mjs` 的辅助脚本 |

`run_cli.mjs` 与 `dump_pmx_node.mjs` 已改为相对路径引用本仓库的 `re6-mod-assistant`。其余脚本仍引用本地工程目录（`D:\Documents\Warfarin_RE4R_Leon\...`、`D:\tools\blender\portable\scripts\addons` 下的 `RE_Mesh_Editor` / `Modding_Toolkit`、`D:\re6test\warfarin\...`），并且依赖 `meta/` 里的上一步输出，**不能开箱即用**。

路线说明、已完成工作和下一步见 [`../../docs/RE4R_PIPELINE.md`](../../docs/RE4R_PIPELINE.md)。
