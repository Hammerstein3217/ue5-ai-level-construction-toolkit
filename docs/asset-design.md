# 独立道具的建模规划与灰模验收

各类新资产先做[参考识别、局部补查和误差反馈](reference-workflow.md)。把有依据的机位和部件决策绑定到 `design.reference`。普通档检查 UE 源几何，Hero 同时检查灰模和最终游戏网格。研究记录可先于任何建模操作独立生成。

## 从文字和参考确定档位

Agent 根据使用距离、主要视角和编辑目标选择表现方式。命令行按下列优先级解析，无需依赖物品名称或提示词中的固定关键词。

1. 命令行 `--quality standard` 或 `--quality hero` 优先，其次为配方顶层的 `quality`。
2. 未指定档位时，`design.use` 为 `first_person`、`closeup`、`showcase` 自动选 Hero。`background`、`blockout`、`standard` 沿用普通档。
3. 没有 `design` 的存量配方继续按原有档位处理。旧 Hero 新构建会额外生成灰模和取景检查，但不声称有独立形状依据。Hero v7 使用新构建签名，旧发布目录及其地图引用不变。显式临时降为普通档时跳过 Hero 专用的逐件倒角。

新建高精度道具采用[带规划的完整示例](../examples/reviewed_socket.asset.json)。先确定能被原始图片、用户文字或设计意图支持的形状，然后填写配方。只给文字时自行设计未指定的部分，用 `designed` 标出。单面图未揭示的深度记为 `inferred`，不得宣称是实物测绘值。保留参考、图中方向、比例依据与关键假设。修改模型后保留已有公差，确有证据需要改目标时记录该证据。

## 用形状和编辑意图选择表示

`design.groups` 以稳定的逻辑部件 ID 为键。每个实体别名只分配一次，锚点不计。保留原始建模批次、层级和复用关系，结构记录使用同一逻辑 ID。组内必填 `objects`、`form`、`basis`、`evidence` 和 `reason`。依据分为 `observed`、`specified`、`inferred`、`designed`。证据写明出处与可见特征，理由写明选择该构造和拆分的原因。优先单独核对控制整体纵深、外轮廓或开口的部件。

| form | 判断依据 | 推荐表示 |
|---|---|---|
| primitive | 基础几何的控制参数完整表达外形 | 盒、球、环或楼梯 |
| constant | 侧壁平直，截面沿长度不变 | 挤出、盒、等截面管或网格 |
| varying | 有收分、斜肩、鼓包，截面会改变 | 具名对应的多截面放样、变截面扫掠、曲面或网格 |
| sweep | 轮廓随路径转向 | 圆管、任意截面扫掠或手工网格 |
| shell | 开口、内壁和外形必须同时存在 | 有孔槽的挤出或放样、薄壁扫掠、管、曲面或闭合网格 |
| surface | 双向曲率、表面凹入或局部连续变化 | 曲面片、SDF、径向形变或显式网格 |
| assembly | 两件以上需要共同验证相接、遮挡或装配间距 | 绑定组成件，按组核对多个表面 |

为容易误读的组设置 `"focus": true`，另出一张隔离斜视图。核对搭接时还要查看完整装配的灰模。多件分开建模允许相互遮挡，单一网格内的相交壳会被拒绝。更多限制见[闭壳与截面检查](solid-validation.md)和[曲面构造](surface-construction.md)。

## 让纵深和开口可验证

规划式 Hero 的每组都需要 `tolerance_cm` 和至少一项正向验收目标。单位为厘米，坐标以最终枢轴为原点，使用 UE 轴向。比较对象是 UE 求值后的原始三角面，发生在倒角、减面、UV 和贴图烘焙之前。

- `size_cm` 给出组内全部物体的轴对齐包围盒三轴长度。转动后的组按世界轴测量。
- `probes` 检查指定位置的一条无限直线。沿 X 时 `at_cm` 填 [Y,Z]，沿 Y 时填 [X,Z]，沿 Z 时填 [X,Y]。`hits_cm` 按轴坐标从小到大列出实际应出现的全部表面。跨多个部件时包含遮挡后的面。相邻三角形同一交点在 0.000001 cm 内合并。尽量避开切线和轮廓边。
- `hits_cm` 为空数组表示应当穿空。探针须在组投影的外框内。搭配旁边的实心探针，防止把对错位置误判为开孔。凹槽必须能测到底部和剩余实体。
- `varying`、`sweep`、`shell`、`surface` 至少使用两个不同的非空截面探针，每个至少两次命中。优先分别放在最容易误读的两处。对于有明显形变的物体，额外核对中段和过渡。数量不符或任一坐标超差均会阻断构建。
- 公差与拍摄角度、参考精度、模型用途和采样分辨率匹配。约束只验证写入的观察位置。阴影、材质与透视仍需作者看图复核。

## 执行和复核

在 ALCT 源码目录使用项目配置的 Python、UE 和 Blender。以下为 PowerShell 示例。

```powershell
$recipe = 'examples/reviewed_socket.asset.json'
python -m alct asset preview $recipe
$result = python -m alct asset graybox $recipe | ConvertFrom-Json
if (-not $result.ok) { throw $result.errors[0].message }
$result.data.graybox.views
$result.data.graybox.report
```

作者打开四张正交图和所有局部图，逐件核对侧面比例、端面外宽、顶面变化、开口、连续性和三分之四视角。检查 `report.json` 中各组的目标、实际命中、偏差和视图提示。Agent 负责复核和记录。若发现错误，修订源批次并重新运行上述命令。

```powershell
python -m alct asset build $recipe --reviewed $result.data.graybox.token --review-note $observations
python -m alct asset verify $recipe
python -m alct asset cook $recipe
```

`$observations` 应为本轮观察到的事实与局限。新建带规划的 Hero 缺少复核记录时返回 `GRAYBOX_REQUIRED`。量测或视图失败返回 `GRAYBOX_FAILED`，错误消息中有报告位置。构建会重新求值并核对配方签名、源文件和图片哈希。已修改的文件返回 `STALE_STATE`。令牌用于关联同一份几何与检查记录，无法代替真实看图。已发布且签名一致的包走已有资源核验路径。

`hero.graybox` 保存本次检查记录。随后查看[倒角、UV 和投射结果](hero-surface-validation.md)，区分设计对源几何、源对高模、高低模之间和 UE 重载后的误差。检查来源、照片、可见区域和推断不得混写。

## 复测

- `python -m unittest tests.test_asset_design` 检查档位、绑定、截面差异、开口和过期凭证。
- `python tests/graybox_ue.py` 在新隔离工程验证错位放样、显式重排、通孔和同侧投影的纵深错误。
- `python tests/surface_matrix_ue.py` 在新隔离工程发布三个样件并重复重载检查。射线查询读取已加载的 Geometry 对象所引用的独立网格 LOD0，`prepared_meshes` 记录数量。数据异常返回 `GEOMETRY_NOT_READY`，空命中保留 `null`。世界查询仍包含其他物体和 Landscape。
