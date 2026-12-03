# ALCT 几何编辑

## 安装和检查

1. 在 GitHub Releases 下载适配 Windows x64 和 UE 5.8.4 的 ALCT ZIP，解压到独立目录并进入包含 `alct`、`ue`、`examples` 的文件夹。[GitHub Releases](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases)
2. 在 PowerShell 中将 `$engine` 和 `$env:ALCT_PROJECT` 改成实际的引擎目录和 AGLS 工程文件，再运行下列命令。

```powershell
$engine = 'H:\UE5.8.4\UE_5.8\Engine'
$env:ALCT_PROJECT = 'I:\AGLS v2.0.1 UE5.8\AGLS.uproject'
$env:ALCT_EDITOR = Join-Path $engine 'Binaries\Win64\UnrealEditor-Cmd.exe'
$python = Join-Path $engine 'Binaries\ThirdParty\Python3\Win64\python.exe'
& $python -m alct capabilities
& $python -m alct blockout probe
```

后台命令自动加载包中的 `ue/ALCTEditor`。源码检出也支持从项目 `Saved/ALCT/NativePlugin` 加载本机编译的插件。已验证的引擎为 UE `5.8.4-58902052+++UE5+Release-5.8`，编辑器模块 BuildId 为 `55116800`。如果目标 UE 构建无法加载该模块，使用目标引擎从源码重新编译。[AGLS 构建及验证流程](agls-validation.md)

源数据查询、历史和预检用 Python。提交、碰撞查询及独立重载验证调用 `UnrealEditor-Cmd.exe`。普通几何依赖 UE 的 Python Editor Script 和 Geometry Scripting，原生地形操作需要 ALCTEditor。

## 创建第一个几何文档

```powershell
& $python -m alct geometry execute geometry_demo examples/geometry_batch.json --preview
& $python -m alct geometry execute geometry_demo examples/geometry_batch.json
& $python -m alct geometry query geometry_demo
& $python -m alct geometry query geometry_demo --definition ring
& $python -m alct geometry history geometry_demo
```

`geometry_demo` 是新文档名。示例批次含 `expected_revision: 0`，第一次提交后对应修订 1。详情可通过 `query --id <alias 或 UUID>`、`query --definition <alias>` 或 `query --terrain` 读取，历史修订可通过 `query --revision N` 指定。普通查询默认分页。地图检视使用 `blockout inspect <map>`，支持 `--bounds-cm` 和分页，覆盖 UE 当时已加载的 Actor。

## 操作和坐标

| 操作 | 输入约定 |
|---|---|
| `shape.define` | 定义由别名寻址。形状用 `kind` 区分，源数据独立于对象 |
| `shape.patch` | `set` 替换明确列出的顶层键。数组、场函数或控制点列表按键整体替换。改共享定义用 `scope=definition`，单对象改动用 `scope=instance` |
| `object.create`、`object.instance` | 指定定义或已有对象及位置。每个新对象有独立 UUID。引用对象复制的是定义引用，变换和父级由本次创建参数指定 |
| `object.transform`、`object.delete` | 局部修改位置、旋转、父级或材质，或删除指定对象。解除附着传 `parent: null` 并按所需世界位置设置变换 |
| `mesh.move_vertices`、`mesh.split_face` | 按当前 `shape_sha256` 和局部显式网格索引编辑。拆面插入重心顶点并用三角形替换选中面。部分操作生成独立实例定义 |
| `terrain.create`、`terrain.patch` | 单文档支持一张 ALCT 自有 Landscape。区域是含端点的整数采样坐标 `[x0,y0,x1,y1]`。`raise` 允许负增量，`flatten` 以源原点为高程基准。可给矩形边缘指定 `falloff_cells` |

UE 坐标以厘米计，正 Z 向上。旋转用 UE 的 `yaw_deg`、`pitch_deg`、`roll_deg`，默认零。对象位置和旋转采用父空间，无父级时为世界空间。形状顶点、截面和控制点使用形状局部空间。盒体中心位于局部原点，截面沿局部 Z 放样，显式网格使用原始数据原点。碰撞使用 UE 静态复杂网格或原生 Landscape。需要几何朝向外部形体时，在形状中提供正确绕序。

## 源模型和生成预算

- `extrusion` 和 `profile_loft` 支持验证过的凹轮廓、贯通孔和局部凹痕。放样截面需要有一致的顶点数量和对应顺序。
- `tube_sweep` 使用圆形内外截面和平行运输框架。给出 2–64 个路径点、内外半径和 8–48 个边段。相邻线段须长于外径，转角须在 90° 内。与非相邻段的全局自交仍需另外检测。
- `sdf` 使用负值表示内部。球和盒可做并、差、交和平滑并。显式输入局部 AABB 和采样间距，最多 5 层、64,000 个采样点。拒绝有效域边界切过表面或完全未解析出表面的输入。狭小特征仍需用不同分辨率和实际碰撞复核。
- `radial_deform` 保留显式网格、管道或 SDF 的源定义。每个控制点用局部中心、半径、位移描述，影响域外顶点不变。最多 16 个控制点，总位移与半径比须小于 0.64。
- 显式网格、扫掠、SDF 和形变的输出预算为 8,192 个顶点及 16,384 个三角形。显式网格要求闭合，检查退化、顶点使用情况及边配对。完整流形和自交检查仍待补齐。
- Landscape 支持每轴 63、126、189 或 252 个网格四边形，采样间距 100–1,000 cm，垂直精度 1 cm。单文档最多 128 个地形补丁，重载时核对源层、合成高度和抽样碰撞。

## 提交与验证

`execute` 接受 [JSON 批次](../schema/geometry-2.0.json)，可用文件或标准输入。指定当前 `expected_revision` 和唯一 `request_id`。已有请求按同一输入重试会复用已保存结果。恢复中断提交时可从 `pending.json` 读取原始 `batch` 并重试相同请求。

```powershell
& $python -m alct geometry raycast geometry_demo 100 0 400 100 0 0
& $python -m alct geometry undo geometry_demo --expect-revision 1 --request-id undo-1
& $python -m alct geometry redo geometry_demo --expect-revision 2 --request-id redo-1
```

`raycast` 使用实际 UE Visibility 碰撞。用 `--file rays.json` 可在一次地图加载内查询最多 32 条射线，文件包含坐标数组，每条为 `[startX,startY,startZ,endX,endY,endZ]`。可指定 `--revision N` 检查历史地图。`query --terrain-at X Y` 可读取世界 XY 处双线性源高程、法线和坡度。实际碰撞高度用射线复核。撤销和重做各自生成新修订，通过 CLI 管理。

每次提交生成 `Content/Levels/Testing/ALCT/geo_<文档>_rNNN.umap`，重开校验后在 `Saved/ALCT/geometry/<文档>/` 写入对应源数据快照。备份时同时保留两处。手工修改已保存地图会使后续写入返回 `EXTERNAL_EDIT`。仍需编辑或试验时，从原版本继续提交或在 UE 另存副本。

几何后端可在同一项目中生成新的非分区地图。已有混合场景由 `blockout inspect` 只读检查，UE 自带编辑器事务仍需在活动会话内验证。测试矩阵命令见 [能力审计](kernel-audit.md)。
