# AGLS 森林地形与道路白盒

在 ALCT 白盒计划里加入 `terrain` 字段，就能用同一 CLI 创建原生 Landscape、营地平台、道路线和碰撞路面。UE 地图使用原生 Landscape、Dynamic Mesh Actor 和 Spline Component。开图和普通编辑使用 AGLS 已有的 UE 组件，施工和校验时 CLI 临时加载 ALCTEditor。

- [第一版计划](../examples/forest_agls.json) 用于验证 604.8 米见方的地形、三处营地、两条 6 米宽的道路，以及道路绕开一个预留区域。营地标高分别为 10、36 和 58 米。地图内有白盒营地标记。
- [第二版计划](../examples/forest_agls_r002.json) 把营地 C 抬高至 61 米，随之调整其标记与连接道路。启用增量施工时，原始关卡通过包指纹和验证凭据核对，输出保存到下一版关卡。
- [地形与道路 Schema](../schema/terrain-1.0.json) 可作为 AI 输入说明。

## 给 AI 的输入

| 字段 | 含义 |
|---|---|
| `origin_cm`, `quads`, `cell_cm` | 网格原点为 UE 世界坐标。Quads 可以是 63、126、189 或 252，步距为 100–1000 cm 的整数。网格索引 `[x,y]` 映射到 `origin + index × cell_cm`。 |
| `elevation_cm`, `noise_cm`, `seed` | 基础标高沿西南至东北变化，叠加有种子的低频起伏。标高是 UE 世界 Z。 |
| `camps` | 用索引 `cell` 定中心，`elevation_cm` 定核心标高。`radius_cm` 为平坦范围，`blend_cm` 为接回原地形的范围。 |
| `roads` | 用 `from` 与 `to` 连接营地 ID。`width_cm` 为完整路宽，`max_grade` 为纵坡比例，`0.12` 即 12%。`cut_fill_cm` 控制道路中心线最大挖填幅度，默认 250 cm。 |
| `avoid_cells` | 可选的禁铺路矩形。道路中心与挖填边坡一起避开，矩形坐标是包含边界的网格索引。 |
| `material` | 可选的现有 Landscape 材质包路径。 |

道路先寻路，再按道路宽度、坡度、挖填和营地标高约束确定中心线。遇到断开的避让域、超出坡度的剖面或路幅放不下的转弯时，预览返回 `ROAD_INFEASIBLE`。道路 Spline 使用与碰撞路面一致的线性点。营地中央使用平整高程。

网格按 UE Landscape 组件和高度采样布局生成。[Epic Landscape 技术指南](https://dev.epicgames.com/documentation/unreal-engine/landscape-technical-guide-in-unreal-engine)

## 提交与校验

按几何操作手册配置 `$python`、`ALCT_PROJECT` 和 `ALCT_EDITOR`。命令行会加载下载包中的 ALCTEditor，源码工作区可使用项目中的 `Saved/ALCT/NativePlugin`。[安装说明](geometry-workflow.md#安装和检查) · [原生模块构建说明](agls-validation.md#复现原生模块构建和探针)

```powershell
& $python -m alct blockout verify examples/forest_agls.json
& $python -m alct blockout verify examples/forest_agls_r002.json
& $python -m alct blockout inspect /Game/Levels/Testing/ALCT/forest_agls_r002 --limit 12
```

使用新 `plan_id` 创建自己的系列，然后按白盒步骤执行 `preview` 与 `apply`。预览默认输出营地高程、道路长度、坡度及增量影响摘要。需要详细路径时传 `--details`。没指定 `player_start_cm` 时，施工从编号最前的营地或地形中央选择出生点，并检查 AGLS 玩家胶囊和地面。

施工范围是新建的非 World Partition 白盒地图，或带有效凭据的上一版 ALCT 白盒。增量阶段只写自建 Landscape 的 `ALCT_Terrain` 编辑层。网格尺寸、原点、步距和 Landscape 材质在同一系列修订内固定。外部保存或新增人工编辑层会触发保护。样例包含地形、营地标记和道路。植被布置、完整路口设计、导航和 PIE 体验留待后续。
