# 在 ALCT 发布 PBR 游戏资产

参考驱动的资产在发布前按[通用参考流程](reference-workflow.md)核对证据、几何决策与局部偏差。

制作新近景资产时先读[建模规划与灰模验收](asset-design.md)。[闭壳与截面检查](solid-validation.md)、[扫掠与曲面](surface-construction.md)和[局部倒角与贴图](hero-surface-validation.md)分别说明构造和验收范围。

`asset` 把一组可编辑的 ALCT 几何发布为一个独立的 UE Static Mesh。每个材质槽都有主材质、可调材质实例和所用的贴图。运行时只需要 UE 原生资源。构建过程保留原始几何及关卡，不会向地图放置 Actor。

## 从双材质管座开始

在已安装 ALCT 桌面版的 UE 工程根目录运行以下 PowerShell 命令。将 `$recipe` 换成解压目录中的示例文件路径。桌面命令会读取安装时配置的工程和 UE 路径。

```powershell
$cli = '.\Saved\ALCT\Desktop\alct-cli.cmd'
$recipe = 'D:\Tools\ALCT-Paper-Layout-v0.11.0\examples\pipe_socket.asset.json'
& $cli asset preview $recipe
& $cli asset build $recipe
& $cli asset cook $recipe
```

[管座配置](../examples/pipe_socket.asset.json)读取同目录的[几何批次](../examples/pipe_socket.geometry.json)，合并底板、管身、圆环和四颗螺栓。两个材质槽分别使用喷漆和钢材参数。示例用参数展示基础表面，贴图工作流见下文。

也可以在 ALCT 源码根目录按[几何手册](geometry-workflow.md#安装和检查)设置 `$python`、`ALCT_PROJECT` 和 `ALCT_EDITOR`。所有步骤均接收同一个配置文件，支持用 `--project` 和 `--editor` 指定目标。

```powershell
& $python -m alct asset preview examples/pipe_socket.asset.json
& $python -m alct asset build   examples/pipe_socket.asset.json
& $python -m alct asset verify  examples/pipe_socket.asset.json
& $python -m alct asset export  examples/pipe_socket.asset.json
& $python -m alct asset cook    examples/pipe_socket.asset.json
```

| 步骤 | 检查和产物 |
| --- | --- |
| `preview` | 在本地校验源几何、材质、槽分配和贴图路径，计算输出路径。无需启动 UE。这一步只返回数据。 |
| `graybox` | Hero 精修前用 UE 求值，输出正交灰模图并检查预设截面。启用设计规划时，首次构建需提供本轮令牌和观察记录。 |
| `build` | 在隔离工程生成包，再用第二个 UE 进程重载。检查通过后把整个目录移入目标 Content。相同输入复用已有目录并重新验证。 |
| `verify` | 在目标工程从磁盘读取包，检查源三角形数、切线、UV、材质图、贴图设置、碰撞和 Nanite 配置。 |
| `export` | 验证后把带两套 UV 的源模型导出到 `Saved/ALCT/exports`。路径在 `verified.fbx`。适合交给绘制贴图或烘焙高模细节的工具。 |
| `cook` | 重新验证，复制本次发布的资源到全新测试工程，仅指定 SM 包作为 Windows Cook 入口，核对实际生成的全部依赖包和编译日志。 |

Python CLI 的结果在 `data` 下，桌面命令直接返回其中的字段。将 `mesh` 的值粘贴到 UE 内容浏览器，或用 `& $cli asset-add '/Game/.../SM_PipeSocket'` 把该包加入工作台资产库。使用真实返回路径替换省略部分。把静态网格放入最终关卡，或通过项目的资产管理规则纳入打包。

## 高精度硬表面道具

Agent 根据用户要求和观看用途决定精度。显式档位优先。CLI 对 `design.use` 为 `closeup`、`first_person` 或 `showcase` 的配方默认使用 Hero，其他用途和未指定设计的旧配方默认使用普通档。下面的无设计规划示例用于兼容旧配方。新近景资产使用[带规划的管座配方](../examples/reviewed_socket.asset.json)。

```powershell
& $cli asset preview $recipe --quality hero
& $cli asset build   $recipe --quality hero
& $cli asset verify  $recipe --quality hero
```

Python CLI 同样支持该参数。用命令行切换时，后续 `export`、`cook` 也要使用相同档位。`--quality standard` 可显式切回普通档。两档输出目录独立。白盒、普通资产和 `preview` 都不启动 Blender。

首次构建需要 Blender 5.x。未自动找到时，将环境变量 `ALCT_BLENDER` 指向 `blender.exe`。

1. **重建低模**　Blender 按部件制作高模并重建低模倒角。对光滑密网格，尝试 QuadriFlow 并把顶点投回原表面。按部件检查拓扑、双向采样偏差和体积变化。超差时尝试保形简化、增加面数或保留原部件。
2. **高转低烘焙**　展开低模 UV 后，Cycles 使用 Selected to Active 逐件隔离投射 Base Color、切线法线和 ORM。自动生成投射笼，用零边距探测漏投，再在低模上叠加输入贴图和接触 AO。
3. **交付**　UE 只发布低模及其材质和贴图。构建结果里的 `hero.blend` 指向含内嵌贴图的 `Hero.blend`。默认显示 `ALCT_Low`，可在大纲视图中显示隐藏的 `ALCT_High` 作比较。手修时另存副本，保留原文件和 `review.json` 供专属贴图复用。

| `hero` 参数 | 默认值 | 用法 |
| --- | --- | --- |
| `low_ratio` | 0.35 | 低模相对高模的目标三角面保留比，范围 0.05–1。拓扑和形体精度优先，实际保留比可能更高。 |
| `max_deviation_cm` | 0 | 双向采样允许的最大表面偏差，单位厘米。0 表示按部件自动设置，范围 0–100000。 |
| `cage_cm` | 0 | 投射笼外扩距离，单位厘米。0 表示自动设置，范围 0–100000。 |

- **分辨率与轮次**　默认贴图为 1024 × 1024，成品预览两轮。需要增加细节时可在配置顶层同时写入 `"quality": "hero"` 和 `"hero": {"resolution": 2048, "rounds": 3}`。
- **可平铺贴图**　使用 `finish.uv_mode` 的默认值 `box`，由 `uv_tile_cm` 控制平铺尺寸。Blender 将它们重采样到整套资产的图集上。
- **专属绘制贴图**　使用 `"quality": "hero"` 和 `finish.uv_mode=unwrap`。先移除输入贴图及相关参数，构建并导出 Hero FBX，按低模 UV0 绘制。保持源几何、分槽和 `finish` 设置不变，回填贴图路径，并将原 `review.json` 的 `mesh_uv_sha256` 填入 `hero.source_uv_sha256`。系统从同一工程的 `Saved/ALCT/hero` 读取匹配的低模和 UV，复核形体偏差，跳过减面和重新展开。需要新拓扑时先生成新布局，再转绘或重烘焙旧贴图。
- **验收**　从 `hero.review` 打开 `review.json`。在 `retopology` 比较实际高低模三角面数、各部件处理方式、偏差和体积，在 `projection` 核对投射笼和漏投。对比高低模的轮廓与开孔。按报告目录打开 `uv.rounds` 和 `beauty.rounds` 中的 `views[].file`，看棋盘格是否变形，再对比首末轮各视角的接缝、边缘高光、串色和磨损。自动指标用于筛查问题，仍需对照参考看图。修订后重新预览、构建和复看。

## 配置源几何

[配置规范](../schema/game-asset-1.0.json)使用 UTF-8 JSON。相对路径从配置文件所在目录解析。下面的最小配置可独立运行。

```json
{
  "schema_version": "1.0",
  "name": "SteelCover",
  "source": {"shape": {"kind": "box", "size_cm": [48, 36, 3]}},
  "pivot_cm": [0, 0, -1.5],
  "finish": {"bevel_cm": 0.18, "bevel_segments": 3, "uv_mode": "unwrap"},
  "materials": {"Steel": {"base_color": [0.56, 0.57, 0.59], "roughness": 0.34, "metallic": 1}},
  "collision": "box"
}
```

`source` 三选一。

- `{"shape": ...}` 提供一个 [Geometry 2.0 形状](../schema/geometry-2.0.json)。默认对象名为 `body`。
- `{"batch": "model.json"}` 指向从修订 0 开始的完整 Geometry 2.0 批次。可包含复用定义、实例、父子层级及锚点。
- `{"document": "my_prop", "revision": 3}` 读取项目内已保存的指定修订，核对源数据指纹。无需切换当前地图或回滚文档。

所有实体在同一模型中保留各自的表面和父子变换，锚点仅参与变换。可用 `pivot_cm` 指定源空间内成为新原点的位置。合并操作不做布尔并集，开孔和零件相接处需在源模型中处理。需要独立移动的门、旋钮等应各自发布。已有 UE 静态网格引用和 Landscape 不属于这一建模输入。

`materials` 的键是材质槽名。单槽自动覆盖所有实体。多槽时用 `slots` 指定每个对象别名对应的槽，例如 `{"base":"Paint","rim":"Steel"}`。发布使用配置中的 PBR 参数，源白盒的颜色和材质路径仅用于白盒预览。

## 表面与贴图

下表为普通档设置。Hero 档的倒角和图集由 Blender 处理，使用上文的贴图流程。

| finish 参数 | 默认值 | 用法 |
| --- | --- | --- |
| `normal_angle_deg` | 60° | 按角度和面积加权。超过阈值保留硬边。源 mesh 的显式阈值优先。 |
| `bevel_cm` | 0 | 非零时对锐边生成真实倒角。宽度要小于最薄局部尺寸的一半。默认保留源轮廓。 |
| `bevel_segments`、`bevel_angle_deg` | 3、45° | 控制倒角段数和锐边选择。 |
| `chord_error_cm` | 0.05 | 球和圆环按半径与弦高计算分段。管道在源形状上调节 `sides`。 |
| `uv_mode`、`uv_tile_cm` | box、100 | 平铺材质用盒投影，单位为厘米。专用纹理用 `unwrap` 自动展开和打包 UV0。 |
| `lightmap_resolution` | 128 | 独立 UV1 的打包分辨率，取 32 到 4096 的二次幂。 |

贴图制作时先用 `unwrap` 和基础参数构建，再用 `export` 导出带 UV 的 FBX。在绘制工具中以 UV0 为基准，导出 PNG 或 TGA。保持几何、分件和展开参数一致，再将贴图路径填入原材质槽后重新构建。下面是一个槽的内容。

```json
{
  "base_color": [1, 1, 1],
  "uv_scale": 1,
  "normal_format": "directx",
  "normal_strength": 1,
  "textures": {
    "base_color": "Textures/Cover_BC.png",
    "normal": "Textures/Cover_N.png",
    "orm": "Textures/Cover_ORM.png"
  }
}
```

- **底色**使用 sRGB 贴图，`base_color` 参数为线性 RGB 乘色。
- **法线**使用线性切线空间贴图与 MikkTSpace 切线。DirectX 为默认方向，OpenGL 输入用 `"normal_format":"opengl"` 翻转绿通道。强度只缩放 XY，再归一化。
- **ORM** 的 R、G、B 分别表示环境遮蔽、粗糙度、金属度，按线性遮罩导入。也可以删除 `orm`，分别给出 `ao`、`roughness`、`metallic` 贴图，各取 R 通道。
- 无对应贴图时，AO、粗糙度和金属度默认分别为 1、0.5 和 0。有对应贴图时，标量作为乘数，默认 1。贴图使用的 `uv_scale` 默认为 1。

## 碰撞、版本和验收

- `collision` 默认 `convex`，生成简化凸包。规则道具可用 `box`。需要按表面保留开孔的静态场景件可用 `complex`，这类碰撞不适合物理模拟。使用 Nanite 时也要检查回退网格和实际通行。
- `nanite` 默认为 false。开启时同时保存显式切线。报告中的 `triangles` 是完整源模型面数，`lod0_triangles` 在 Nanite 下可能是简化回退网格面数。
- 默认输出 `/Game/ALCT/Assets/<名称>_<指纹>/SM_<名称>`。可通过 `folder` 更换运行时目录。几何、表面参数或贴图内容改变后会得到新目录。已有地图引用保持原版本。手工修改的同名包不会被覆盖。保留源批次、配置文件及原贴图，以便再次构建和核对。
- 验证记录保存在 `Saved/ALCT/assets`。隔离测试工程和 Cook 日志在 `Saved/ALCT/asset_jobs`。Cook 检查覆盖 Windows SM5 和 SM6 下的资产依赖。整款游戏的地图清单、项目插件、平台设置、性能、角色碰撞和镜头表现需要在目标项目单独验收。
- ALCT 不再按固定顶点或三角面数拒绝或切开模型。内存、UE 的索引表示和生成器采样仍有约束。验证包含闭合、退化、UV 覆盖、打包 UV 重叠和切线有效性。复杂自交和美术效果仍需查看模型。

## 回归测试

```powershell
& $python -m unittest discover -s tests -q
& $python tests/game_asset_ue.py --project $env:ALCT_PROJECT --editor $env:ALCT_EDITOR
& $python tests/hero_asset_ue.py --project $env:ALCT_PROJECT --editor $env:ALCT_EDITOR
```

第二条命令在项目 Saved 下的隔离工程测试高密度显式网格、独立遮罩、OpenGL 法线、倒角、层级、多材质、Nanite、FBX 导出和独立 Cook。结果写入测试工程的 `results.json`。

第三条命令需要 Blender 5.x。它在隔离工程构建普通档和 Hero 档，验证双槽共享图集、两轮三视角渲染、已有产物复用、FBX、Windows Cook 以及换图后保留原网格与 UV。
