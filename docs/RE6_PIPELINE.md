# RE6 路线（MT Framework / PC / DX9）

> 目标：把任意 PMX 模型转换为《生化危机 6》Steam PC / DX9 的角色替换 MOD。
> 状态：流程已在真实模型上验证（见 `examples/warfarin/`）；通用模块只完成了 **source 导出** 与 **deploy**，图集 / 绑定 / 打包待按 [`CONVERSION_SPEC.md`](CONVERSION_SPEC.md) 抽象。

## 1. 路线概览

- **游戏数据**：`nativePC/arc/DX9/*.arc`。ARC 容器头为 `ARC\0\x07\0`，后接定长表项（`64s key, u32 hash, u32 csize, u32 flags, u32 offset`，zlib 压缩）；条目包括：
  - `.mod`：模型（骨架、层级、绑定矩阵、子网格、顶点 / 权重 / 法线 / 切线 / UV、面索引）；
  - `.tex`：游戏贴图（BC1/BC3 等 + mip 链）；
  - `.mrl`：材质库（材质列表、贴图槽、着色参数）。
- **两种母版形态**（任选其一，作为工程 `target.master`）：
  - **A. 已验收 MOD 母版 ZIP**：同角色、已验收的角色替换包（内含完整 ARC 集合；骨架可为 51 骨 Ada-core 体系）。在母版基础上只替换主体、图集与材质块。
  - **B. 游戏原版 ARC 母版**：直接以游戏原版该角色的 ARC 集合为底（沿用原版骨架，骨数随角色不同），需要额外隐藏原版分离部件（头 / 脸 / 手等独立网格）并处理其贴图。
- **工具链**：Blender 4.3 + MMD Tools + RE6 Model Editor（`core.arc / bc / tex / mrl / mod211 / model / validate`）、Code X TEX（`codex_re6_tex_codec`、`RevilToolset`）、FluffyQuack ARCtool、7-Zip、Python 3 + `numpy` / `scipy` / `Pillow` / `psutil`。

## 2. 阶段 ①：体检与规划【通用 ✅】

```powershell
node re6-mod-assistant/cli.mjs inspect --source "<model.pmx>" --game re6
node re6-mod-assistant/cli.mjs register_master --game re6 --target <角色> --master "<母版ZIP>"
node re6-mod-assistant/cli.mjs plan --game re6 --source "<model.pmx>" --target <角色> --write-preset
```

- `inspect` 给出姿态（A/T-pose）、包围盒、未加权 / 超 4 骨统计、每材质双面后 65,535 顶点预警、半透明 / 描边材质、缺失贴图、X→Y 骨预映射与未知加权骨；
- `plan --write-preset` 导出 `preset.json`（`directMap` / `foldToAncestorMap` / `unresolved`），供绑定阶段使用；
- 对 `re6` 路线，目标骨是「角色功能骨」（`root / waist / spine_0 / spine_1 / neck / head` + 左右 `clavicle / upperarm / forearm / hand / thigh / calf / foot / toe` 等），映射预设的 value 即这些角色名。

## 3. 阶段 ②：源导出【通用 ✅】

`toolkit/re6/source_export.py`（Blender 内运行）：

```powershell
blender -b --python-exit-code 1 -P toolkit/re6/source_export.py -- "<model.pmx>" "<out_dir>"
```

输出 `source.npz`（`v, n, uv, faces, ids, weights`）与 `source.json`（`materials[]`、`bones[]`，含贴图文件名、diffuse、双面标记、三角区间、UV/空间包围盒、每骨 `hits`/`mass`）。规则详见 [`PIPELINE.md`](PIPELINE.md) §3。

## 4. 阶段 ③：图集与 `.tex`【参考实现，待抽象】

目标：把一个模型的所有不透明材质焙进**一张** RE6 `.tex`（母版主体材质只有一个图集槽位）。

通用做法（样例已跑通）：

1. **白名单**：读取 `source.json` 的材质表；未知材质直接报错。
2. **网格装箱**：图集按 512 px 为一格（默认 4096² = 8×8 格）；每个材质分到 `s×s` 格（`s` 由贴图分辨率 / 细节量决定）；格子内缩放并四周补 12 px 环绕边，防止双线性采样渗色。
3. **材质策略**（工程配置）：
   - `exclude`：整材质不打包（典型：半透明玻璃罩）；
   - `useDiffuse`：无贴图材质 → 用 diffuse 纯色填充；
   - `alias`：借用其它材质格子（或确认纯白的格子）；
   - `opaque`：半透明改不透明近似（如薄纱按白布处理）。
4. **编码**：RGBA → BC1/DXT1，按边长生成完整 mip 链（4096 → 13 级）；`bc.build_tex` 生成字节，再用母版参考 `.tex` 的头部 `tex.from_dds(template, dds)` 得到目标 `.tex`；
5. **回验**：`tex.parse` 断言尺寸 / 格式 / mip 数，`codex_re6_tex_codec` 独立解码，DDS 载荷逐字节一致；写出 `materials.json`（每个材质在图集里的 `x, y, w` 区域），供绑定阶段重映射 UV。

输入：`source.json` + 源贴图 + 母版 `.tex` 模板；输出：图集 `.tex`（及预览 PNG / DDS）、`materials.json`。

## 5. 阶段 ④：几何与绑定【参考实现，待抽象】

目标：把源网格绑到母版骨架，写出与母版同构的 `.mod`（骨架、材质表、绑定矩阵全部沿用母版，只换网格）。

通用做法（样例已跑通）：

1. **读母版**：`mod211.Mod211.parse` 解析母版主体 `.mod`；用 `model.from_mod` 得到可编辑文档；断言骨数与结构符合该路线。
2. **角色骨表**：按 `fn_id` 定位 `root / waist / spine_0 / spine_1 / neck / head` 与四肢链（手臂 `clavicle→upperarm→forearm→hand`，腿 `thigh→calf→foot→toe`）。同一路线下 `fn_id` 一致，与模型无关。
3. **权重映射**：按 `preset.json`（`directMap` + `foldToAncestorMap`）+ 沿父链回溯，把每根源加权骨映射到目标角色骨；生成 `binding.json`。
4. **比例适配**
   - `scale = 目标上臂高度 / 源上臂高度`；
   - 用标准骨做垂直锚点（地面、踝、膝、髋 / 大腿、上臂、颈、头、顶），`np.interp` 连续插值高度、前后偏移与横向展宽；
   - **头部刚性**：按头骨权重把头部整体替换为 `(v − 头骨) × scale + 目标头骨`；
   - **手臂分段**：上臂 / 前臂 / 手三段按关节旋转 + 沿骨轴伸缩，按权重混合；肩部披风用混合旋转的逆矩阵回推以保住体积。
5. **可选修正项**（配置触发）
   - `weightTransfer`：无目标物理的长链（披风下摆等）权重按高度渐进转移到躯干骨；
   - `geometricNormals`：部分衣料材质按姿态中间态的几何面法线修正顶点法线；
   - `shoulderRelax`：在多个手臂角度下约束特定材质三角形的投影面积，L-BFGS-B 做局部有界修正。
6. **权重与图集**：每顶点取最大 4 骨并归一化；按 `.mod` 权重编码量化（SNORM 槽向下取整 / half 槽向下量化 / 末槽残差）；UV 按 `materials.json` 映射进图集并断言在 [0,1]。
7. **子网格与双面**：材质按 **唯一顶点数 ≤ 32767** 装箱分组（双面后 ≤ 65,535），每组复制反向面 + 反向法线，`model.compute_tangents` 生成切线，`model.Part(...)` 继承母版的材质 / 分组 / LOD 字段。
8. **写盘与校验**：`model.to_mod(doc).serialize()` → `mod211` 重新解析 → `validate.validate()` 为空 → 断言骨数、`lmat/amat/remap` 与母版一致 → `decode_vertices` 回读检查权重 / 法线 / UV。

输出：`build/<name>.mod`、`reports/binding.json`、`geometry.json` 等。

## 6. 阶段 ⑤：打包【参考实现，待抽象】

通用做法：

1. 以母版 ARC 集合为底（母版 ZIP 或游戏原版 ARC），逐 ARC 用 **ARCtool** 解包到 `work/<stem>/`，读取其有序清单 `<arc>.txt`；
2. 只允许以下改动（其余条目必须逐字节不变）：
   - **主体 `.mod`**：`package.bodyEntries` 指定的条目 → 新 `.mod`；
   - **图集 `.tex`**：母版中主体材质（MAT3）albedo 指向的图集贴图 → 新图集 `.tex`；
   - **`.mrl` 材质块**：把 MAT3 材质的常量 `block` 重置为游戏原版对应 `mrl` 的值（保持长度；贴图引用与其它材质不动）；
   - **原版母版（形态 B）额外项**：把原版分离部件（头 / 脸 / 手等网格）设为不绘制（`lod=0, lodMask=0` 且三角形面积归零），非图集贴图填占位（`bm` 用新图集，`mm/nm` 用平坦占位）；
3. ARCtool 按原清单顺序重打包（`-RE6 -pc -txt -v 7 -c <stem> <arc>.txt`）；`compare()` 逐条目解析新旧 ARC，断言条目数 / 顺序 / 类型一致，**只有白名单路径允许哈希不同且等于预期**；
4. 未改动的支撑 ARC 直接拷贝；写 `manifest.json`（每个 ARC 的条目数、改动条目、母版 / 候选哈希）；
5. 组装包：`<NAME>/modinfo.ini` + `Readme.txt` + `nativePC/arc/DX9/*.arc`，ZIP 单一顶层目录。

## 7. 阶段 ⑥：回读与审计【`verify` 通用 ✅，深度审计待抽象】

1. 从最终 ZIP 解包重做 ARCtool 解包、revil `mod_to_gltf`、Blender（RE6 Model Editor importer）重导入、7z 测试；
2. `node re6-mod-assistant/cli.mjs verify --game re6 --target <角色> --master <母版> --candidate <ZIP> --json`（通用）；
3. 深度审计：模型有效性 / 权重归一化 / 双面对称 / 贴图解码一致 / ARC 逐条目哈希 / 渲染逐像素对比 / 版本间量测（阈值随工程而定）。

## 8. 阶段 ⑦：部署【通用 ✅】

```powershell
python -m toolkit.re6.deploy "<mod.zip>" status  --game "<RE6 游戏根目录>"
python -m toolkit.re6.deploy "<mod.zip>" install --game "<RE6 游戏根目录>"
python -m toolkit.re6.deploy "<mod.zip>" restore --game "<RE6 游戏根目录>"
```

适用于任意 `<Top>/nativePC/arc/DX9/*.arc` 布局的 RE6 MOD ZIP：`status` 只读分类（与包一致 / 与备份基线一致 / 其它）；`install` 首次自动备份原文件并记录哈希，拒绝覆盖未知状态，运行中进程检查，原子替换 + 装后哈希复核 + 失败回滚；`restore` 还原基线（并删除安装时新建的文件）。详见 [`toolkit/README.md`](../toolkit/README.md)。

## 9. 通用化进度

| 阶段 | 状态 | 位置 |
|---|---|---|
| ① 体检 / 规划 / 骨映射 | ✅ | `re6-mod-assistant/` |
| ② 源导出 | ✅ | `toolkit/re6/source_export.py` |
| ③ 图集与 `.tex` | 🚧 参考实现 | `examples/warfarin/re6_sherry_rc2/atlas.py` 等 |
| ④ 绑定 | 🚧 参考实现 | `examples/warfarin/re6_sherry_rc2/bind.py`、`shoulder.py`；`re6_leon_rc1/bind.py` |
| ⑤ 打包 | 🚧 参考实现 | `examples/warfarin/*/package.py` |
| ⑥ 离线校验 | ✅ 结构校验 / 🚧 深度审计 | `re6-mod-assistant` + 样例 `readback.py` / `audit.py` / `measure.py` |
| ⑦ 部署 | ✅ | `toolkit/re6/deploy.py` |

## 10. 离线验收硬门槛

- `mod211` 回读骨数符合路线（51 骨 Ada-core 或原版角色骨数），`validate` 无错误；
- 每子网格双面后 ≤ 65,535 顶点；权重归一化、0 未加权、最多 4 骨、无负权重；
- 包内 ARC 数量、`modinfo.ini`、`Readme.txt`、单顶层目录符合母版口径；
- 每个 ARC 的条目顺序 / 类型 / 标记与母版一致，改动只落在白名单；
- 图集 `.tex` 为 4096² DXT1、13 级 mip，与导出 DDS 一致，Code X 解码一致；
- **从最终 ZIP 重新解包**重做以上检查；任何打包后改动都要重新打包、重新回读。

## 11. 第一版范围与已知限制

- 只做主体替换：不含物理、面部 morph、独立手指动画、表情、语音、武器 / 佣兵服装。
- 手指合并到手部（若目标骨架没有指骨）；披风下摆权重转移到躯干；无物理，极端动作可能穿插。
- 透明材质按策略处理（省略 / 不透明近似）；原版母版路线中的占位贴图为平坦色。
- 只对应目标游戏版本与母版；换角色 / 母版需重新验证。
