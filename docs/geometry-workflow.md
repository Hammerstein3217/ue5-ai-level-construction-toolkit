# ALCT 几何编辑

## 安装和检查

1. 解压 v0.11.0 源码包，在 PowerShell 进入包含 `alct`、`ue` 和 `examples` 的目录。可选的工程内安装方式是把 `ue/ALCTEditor` 复制为工程的 `Plugins/ALCTEditor`，或将 v0.6.0 的独立插件包解压到工程的 `Plugins`。确认最终路径为 `Plugins/ALCTEditor/ALCTEditor.uplugin`。如果需要在编辑器中启用插件，可从 **Edit → Plugins** 启用 **AI Level Construction Toolkit Editor** 并重启编辑器。[GitHub Releases](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases)
2. 将 `$engine` 和 `$env:ALCT_PROJECT` 改成实际的引擎目录和目标工程文件，再运行下列命令。

```powershell
$engine = 'C:\Program Files\Epic Games\UE_5.8\Engine'
$env:ALCT_PROJECT = 'D:\Projects\MyProject\MyProject.uproject'
$env:ALCT_EDITOR = Join-Path $engine 'Binaries\Win64\UnrealEditor-Cmd.exe'
$python = Join-Path $engine 'Binaries\ThirdParty\Python3\Win64\python.exe'
& $python -m alct capabilities
& $python -m alct blockout probe
```

后台命令启用引擎内置的 Python Editor Script 和 Geometry Scripting。需要原生功能时，优先使用工程 `Plugins/ALCTEditor` 下的安装，其次使用完整包提供的 `ue/ALCTEditor`，源码检出也可使用工程 `Saved/ALCT/NativePlugin` 下已有的本机编译产物。预编译插件适用于 Windows 上的 UE `5.8.4-58902052+++UE5+Release-5.8`，编辑器模块 BuildId 为 `55116800`。其他引擎构建需要用目标引擎重新编译。[AGLS 构建及验证流程](agls-validation.md)

源数据查询、历史和预检用 Python。提交、碰撞查询及独立重载验证调用 `UnrealEditor-Cmd.exe`。普通几何依赖 UE 的 Python Editor Script 和 Geometry Scripting，原生地形操作需要 ALCTEditor。

### UE 的碰撞与 Lumen

Geometry 和 Paper Layout 构建的实体在同一 Actor 下保留可编辑几何，并用一个原生 Static Mesh Component 显示和碰撞。可复用的网格资产保存在 `/Game/ALCT/Generated/SolidMeshes`，以形状、材质和生成版本标识。发布关卡时应随关卡打包这些依赖。工程资产引用继续使用原资产的材质和碰撞。

用有厚度的闭合几何制作围护，按实体建出门窗、贯通孔和凹槽。玻璃使用工程里的透光材质。UE 的软件 Lumen 用有限分辨率的网格距离场追踪光照，极薄面和大尺度合批仍要用实际游戏尺度复核。照明验收时，固定相机、曝光与天光，比较封闭和打开入口两种状态。

构建等待原生网格编译，检查玩家通道和三角面碰撞，并在独立重载后用简单查询核对上表面高度。带孔和凹槽的轮廓、圆环另做通孔或背板检测。构建结果中的 `native_solid_instances` 是通过检查的原生实体实例数。已有文档在下一次实际构建时升级其旧式动态实体。

共用几何关卡可在新建的空白 UE 工程中使用。AGLS 工程的共用关卡会启用现有的 AGLS GameMode 和默认 Pawn。旧版 `blockout apply` 仍是 AGLS 测试流程。

`object.create`、`object.instance` 及 `object.transform.set` 支持 `color_hex`，格式为 sRGB `#RRGGBB`。颜色保存在对象数据，局部调整无需重算几何。用 `{"color_hex": null}` 清除颜色，或在一条变换操作中同时清除颜色并指定 `material_path`。UE 独立重载时会核对材质实例和颜色参数。[UE 材质编辑 API](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/MaterialEditingLibrary)

## 创建第一个几何文档

```powershell
& $python -m alct geometry execute geometry_demo examples/geometry_batch.json --preview
& $python -m alct geometry execute geometry_demo examples/geometry_batch.json
& $python -m alct geometry query geometry_demo
& $python -m alct geometry query geometry_demo --definition ring
& $python -m alct geometry history geometry_demo
```

`geometry_demo` 是新文档名。示例批次含 `expected_revision: 0`，第一次提交后对应修订 1。详情可通过 `query --id <alias 或 UUID>`、`query --definition <alias>` 或 `query --terrain` 读取，历史源修订可通过 `query --revision N` 指定。普通查询默认分页。地图检视使用 `blockout inspect <map>`，支持 `--bounds-cm` 和分页，返回已加载 Actor 的世界变换、碰撞启用状态、组件碰撞模式和配置。

## 生成灰盒构件

`alct detail list` 给出公寓楼层、室内陈设、车辆、单节电车、街道断面和公园设施的默认尺寸、参数范围与样式。车辆包括轴系、轮胎和真实轮拱，电车转向架可和有轨街道断面对齐。室内陈设含住宅、办公室、受理大厅、拘留区、展厅、车间六套构件。公园节点有喷泉、条椅、带种植层的树池和花坛。

例如将下列数据写入 `placements.json`。位置使用世界厘米，旋转使用度数。沿车辆与街道的局部 `+X` 向前。位置 Z 是建筑室内地面、街面或车轮承托面。

```json
[
  {"id":"avenue","kind":"street_segment","location_cm":[0,0,0],"params":{"tram_tracks":true}},
  {"id":"tram","kind":"street_tram","location_cm":[0,0,0]},
  {"id":"parked_car","kind":"road_car","location_cm":[450,235,0],"params":{"body_style":"wagon"}}
]
```

```powershell
& $python -m alct detail list
$batch = & $python -m alct detail build placements.json --expect-revision 0 --request-id detail-demo | ConvertFrom-Json
if (-not $batch.ok) { throw ($batch.errors | ConvertTo-Json -Compress) }
$batch.data | ConvertTo-Json -Depth 100 | & $python -m alct geometry execute detail_demo - --preview
```

`detail build` 只生成操作批次。确认预览后，把同一批次交给 `geometry execute` 提交。低层命令的组件以 `kit_<ID>` 为共同坐标系，每个部件仍可独立编辑。向已有文档加组件时使用该文档的当前修订、全新请求 ID 和未使用的构件组 ID。街道套件提供直线、平坡断面。坡段、转角、路口及停靠站接入按项目地形衔接。

## 操作和坐标

| 操作 | 输入约定 |
|---|---|
| `shape.define` | 定义由别名寻址。形状用 `kind` 区分，源数据独立于对象 |
| `shape.patch` | `set` 替换明确列出的顶层键。数组、场函数或控制点列表按键整体替换。改共享定义用 `scope=definition`，单对象改动用 `scope=instance` |
| `object.create`、`object.instance` | 指定定义或已有对象及位置。每个新对象有独立 UUID。引用对象复制的是定义引用，变换和父级由本次创建参数指定 |
| `object.transform`、`object.delete` | 局部修改位置、旋转、父级或材质，或删除指定对象。解除附着传 `parent: null` 并按所需世界位置设置变换 |
| `mesh.move_vertices`、`mesh.split_face` | 按当前 `shape_sha256` 和局部显式网格索引编辑。拆面插入重心顶点并用三角形替换选中面。部分操作生成独立实例定义 |
| `terrain.create`、`terrain.replace_base`、`terrain.patch` | 共用关卡支持一张 ALCT 自有 Landscape。`heightmap_r16` 可提供 16 位底图。替换底图沿用原网格。局部修改使用含端点的采样坐标 `[x0,y0,x1,y1]`，可设置 `falloff_cells`。`raise` 允许负增量，`flatten` 以源原点为高程基准 |

UE 坐标以厘米计，正 Z 向上。旋转用 UE 的 `yaw_deg`、`pitch_deg`、`roll_deg`，默认零。对象位置和旋转采用父空间，无父级时为世界空间。形状顶点、截面和控制点使用形状局部空间。盒体中心位于局部原点，截面沿局部 Z 放样，显式网格使用原始数据原点。碰撞使用 UE 静态复杂网格或原生 Landscape。需要几何朝向外部形体时，在形状中提供正确绕序。

## 源模型和生成预算

- `extrusion` 和 `profile_loft` 支持凹轮廓、贯通孔和局部凹痕。放样截面需要有一致的顶点数量和绕序，默认按索引连接。可在每层声明 `point_ids` 明确特征点对应关系。预检按 UE 的侧壁三角形检测自交和堵孔，详见[放样、闭壳与净空](solid-validation.md)。
- `tube_sweep` 使用圆形内外截面和平行运输框架。给出 2–64 个路径点、内外半径和至少 8 个边段。按近景轮廓需要设置边段，例如 96 或 128。相邻线段须长于外径，转角可达 90°。编译时检查成面后的自交，包括不相邻的管段。
- `profile_sweep` 和 `bezier_patch` 分别支持沿路径布置实心或空心截面、制作沿曲面法线加厚的面板。详见[变截面扫掠、薄壁和曲面面板](surface-construction.md)。
- `sdf` 使用负值表示内部。球和盒可做并、差、交和平滑并。显式输入局部 AABB 和采样间距，最多 5 层、64,000 个采样点。拒绝有效域边界切过表面或完全未解析出表面的输入。狭小特征仍需用不同分辨率和实际碰撞复核。
- `radial_deform` 保留显式网格、管道、变截面扫掠、曲面面板或 SDF 的源定义。每个控制点用局部中心、半径、位移描述，影响域外顶点不变。最多 16 个控制点，总位移与半径比须小于 0.64。
- 显式网格、扫掠、SDF 和形变的输出不设固定顶点或三角面预算。拓扑编辑按当前网格实际长度校验索引。每个网格都需闭合，不能自交或出现无拓扑连接的接触。嵌套壳须逐层反转绕序。不同对象之间的装配干涉需要另查。UE 索引类型、内存、计算时间和独立的 SDF 采样限制仍然适用。
- 显式 `mesh` 可设置 `normal_angle_deg`，默认 60°。新建网格按面积和角度加权，较大的折角保留硬边，UV 使用 100 cm 盒投影。已保存的旧白盒继续可读。独立游戏资产请使用 [asset 发布流程](game-assets.md)，可配置倒角、展开、PBR 材质和碰撞。
- 共用关卡支持一个 ALCT Landscape。每轴支持 63–504 个网格四边形，以 63 为步长。水平采样间距 25–1,000 cm，垂直量化步长 1 cm。最多 128 个地形补丁。重载时核对源层、合成高度和抽样碰撞。R16 图层支持需要 ALCTEditor 0.5.0。

## 16 位高度图与手工雕刻

```json
{"origin_cm":[0,0,-200],"extent_cm":[44100,28000],"target_cell_cm":87.5,"controls_cm":[[0,0,0],[44100,0,600],[0,28000,200],[44100,28000,1100]]}
```

```powershell
$ras = & $python -m alct heightmap generate recipe.json --output base.r16 | ConvertFrom-Json
if (-not $ras.ok) { throw ($ras.errors | ConvertTo-Json -Compress) }
& $python -m alct heightmap import base.r16 --quads 504 378 --origin-cm 0 0 -200 --cell-cm 87.5
$batch = @{schema_version='2.0';request_id='import-r16';expected_revision=0;ops=@($ras.data.terrain_create)}
$batch | ConvertTo-Json -Depth 100 | & $python -m alct geometry execute landscape_demo - --preview
```

网格按地块范围和目标间距自动选择。引擎预算上限为 505 × 505 顶点，超出预算时实际间距会变大，响应返回实际 `quads` 和 `cell_cm`。`r16` 文件每点占两个字节，小端行序，沿 `+X` 排列且行方向为 `+Y`。样本 32768 对应 `origin_cm` 的 Z，每差一个数值对应 1 cm。每轴文件顶点数是 `quads + 1`。用相同批次执行 `geometry execute` 可提交预览。

R16 地形在 UE 中有锁定的 `ALCT_Terrain` 和可直接雕刻的 `ALCT_Manual`。保存并切走关卡后，通过 `terrain.patch` 重建局部。预览报告自动改动范围、保留的手工采样和重叠数。重叠时缩小或移动自动修改范围，保持手工区域的完成标高。源网格、坐标、图层顺序和高度透明度需保持一致。单层历史地形仍按原流程读取和施工。

使用 `alct heightmap read-level /Game/Levels/MyLevel --project <uproject> --editor <UnrealEditor-Cmd.exe>` 反读已保存的关卡。结果有 `heightfield`、可直接用于新文档的 `terrain_create` 和关卡文件摘要。托管的 `ALCT_Terrain` 与 `ALCT_Manual` 分开返回。新关卡会分别还原这两层，现有目标以该 Level 的实存手工层为准。若草稿携带了过期的手工快照，先重新读取该 Level。此功能需要 ALCTEditor 0.6.0。

反读支持单个完整加载、轴对齐、XY 采样等距且符合 ALCT 网格上限的非 World Partition Landscape。第三方 Landscape 读取已合成高程，以 1 cm 步长量化，并返回实际最大量化误差。其合成地形可重建到新关卡。ALCT 不会在现有目标里自动接管第三方 Landscape 的编辑层。

## 提交与验证

`execute` 接受 [JSON 批次](../schema/geometry-2.0.json)，可用文件或标准输入。指定当前 `expected_revision` 和唯一 `request_id`。已有请求按同一输入重试会复用已保存结果。中断后可从 `Saved/ALCT/geometry/workspace-pending.json` 读取原请求，并以相同参数重试。

```powershell
& $python -m alct geometry raycast geometry_demo 100 0 400 100 0 0
& $python -m alct geometry undo geometry_demo --expect-revision 1 --request-id undo-1
& $python -m alct geometry redo geometry_demo --expect-revision 2 --request-id redo-1
```

`raycast` 使用实际 UE Visibility 碰撞，返回共用关卡里的首个命中及其文档。用 `--file rays.json` 可在一次地图加载内查询最多 32 条射线，文件包含坐标数组，每条为 `[startX,startY,startZ,endX,endY,endZ]`。`query --terrain-at X Y` 读取双线性源高程、法线和坡度。查看旧修订的数据用 `query --revision N`，要在 UE 中检查旧状态可先撤销，再重做回当前状态。

首个几何提交会创建 `Content/Levels/Testing/ALCT/ALCT_Objects.umap`。此后的几何提交、撤销、重做和文档导入都更新这一张关卡。Outliner 按 `ALCT/<文档>` 分组。各文档的 JSON 历史和共享关卡索引均位于 `Saved/ALCT/geometry/`，备份时与地图一并保存。手工保存导致关卡包指纹变化时，提交会返回 `EXTERNAL_EDIT`。

旧几何文档在下一次编辑时会进入共用关卡。也可以通过 `geometry migrate <文档> --expect-revision N --request-id <唯一请求名>` 导入旧文档的最新源定义。旧版 `blockout` 保持计划修订流程。测试矩阵命令见 [能力审计](kernel-audit.md)。
