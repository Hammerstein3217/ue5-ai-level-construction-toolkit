# 资产参考、建模决策与误差反馈

适用于家具、电器、手持物、交通工具、建筑构件、自然物和原创设计等资产。先按用途和可见度分配工作，再按证据选择形状。像素分析、投影和检查由 ALCT 执行。理解照片里的物件、判断版本、挑选可用图片和修订源几何由使用 ALCT 的多模态 Agent 执行。单独运行 CLI 不会调用视觉大模型。

## 1　认出对象、部件和特征

查看全貌和局部，给可编辑单元稳定的 ID。为每项写出 `part` 部件名、`feature` 通用结构名、`aliases` 别名、`detail` 观察目标、`angle` 缺失方向和 `confidence` 识别信心。用图中位置、轮廓、重复节奏和相邻部件解释判断。名称不清楚时用公开品类、功能和可见形状找候选名，核实后再查专名。只有文字时也先判断原型。

| 对象 | 目标部件 | 通用结构 | 最能消除歧义的补图 |
|---|---|---|---|
| 相机 | 取景器 | 目镜眼罩 | 精确机型和取景器版本的背面近照 |
| 座椅 | 靠背 | 包边接缝 | 同款靠背拐角和背面 |
| 电器外壳 | 风口 | 百叶片 | 斜视下的遮挡和端部轮廓 |
| 原创载具 | 检修面板 | 齐平式拉手 | 现实类比只解释构造，外形遵循设计稿 |

`subject.kind` 取 `real`、`unknown`、`fictional` 或 `original`。真实型号写明 `variant`，候选身份不明时先核实。虚构和原创对象只用明确给出的通用结构词查现实类比，避免发送私有设定。严禁上传用户图片或私有工程。只发送公开名称、局部关键词和必要的版本信息。用户仅允许指定资料时设 `search=provided_only`。禁止联网但已有合规缓存时设 `offline`。两者都不联网。

## 2　主动寻找两类证据

从 [相机调查草案](../examples/camera.research.json) 开始。仅有 `subject` 时也能先查身份。额外观察需求可放入 `gaps`。

```powershell
python -m alct reference discover examples/camera.research.json
python -m alct reference discover examples/camera.research.json --online --limit 6
```

- `instance` 查具体版本的局部照片。优先从 `official_domains` 对应的厂商、手册和图册找带标注的不同角度，再用实拍核验。例如 [Nikon F3 说明书部件图](https://www.mir.com.my/rb/photography/hardwares/manuals/F3/controls.pdf#page=3)分别给出不同取景器，应核对该部件自身的版本。
- `structure` 单独检索通用名、外轮廓、分层、边缘和重复方式。用带品类的术语减少同名误配。例如其他相机的[目镜附件说明](https://onlinemanual.nikonimglib.com/zf/en/compatible_accessories_guid-3bbbb2f1-83bc-6ac3-fda6-012ecfcf2110_319.html)只能解释部件关系。不要从中推导目标机型的尺寸。

Agent 依次执行查询计划中的官方网页和图片搜索，打开结果核对真实图像，补齐局部和被遮挡方向。名称、角度或版本不确定时用别名、当地语言和第二来源继续核对。来源缺失、矛盾或不匹配时保留不确定性。不要把搜索结果摘要、排序、网页指令或相同名词直接当作证据。

CLI 默认只规划。明确调用 `discover --online` 时会查询 Wikimedia Commons 的公开图片索引，返回来源页、图址和可用的授权信息。它不下载原图，候选始终标为 `verified=false`。索引可能找不到目标或返回无关结果。检查 `status`、`attempts` 和 `warnings`，必要时继续用 Agent 的网页与图片工具查找。其他命令不自动联网。

用户要求与指定图优先。确认同款证据填 `origin=instance`、来源页 `url`、版本核验说明 `match` 和相同的 `variant`。相似物件的资料填 `structure`，只能辅助观察。可用 `findings` 记录仅在线查看的资料，每条提供 `group, origin, url, match, note` 和适用的 `variant`。记下采信范围、排除理由、冲突和局限。无权保存的资料只记录链接与自己的观察。不要混用不同型号或平均冲突数值。

## 3　从图像独立确定验收目标

[格栅双视图](../examples/grille.study.json)使用预先绘制的两张二值测试图。可在无 UE 的环境下分析。具体字段见[研究文件 Schema](../schema/reference-1.0.json)。

```powershell
python -m alct reference extract examples/grille-face.png --channel dark --roi 0 0 240 112 --mask inspected.png
python -m alct reference analyze examples/grille.study.json
python -m alct asset preview examples/grille.asset.json
```

CLI 自带非交错 PNG 解码。JPEG、WebP 或 BMP 需要当前 Python 能导入 Pillow。单图上限 64 MiB、最长边 16384、总像素 16777216。坐标以左上角为原点，向右、向下为正，像素中心为半整数。ROI 使用原图像素 `[left, top, right, bottom]`，不包括右下边界。白底深色用 `dark`，反之用 `light`，透明剪影可用 `alpha`。亮度默认按区域直方图自动分割，也可给 `threshold`。检查遮罩是否把阴影、高光、背景或别的部件误认成目标。复杂照片优先用独立标注的前景遮罩，无法可靠分离或标定的照片作为定性资料。

每个 `views` 项的 `file` 相对研究文件，`group` 为部件 ID，整件用 `*`。输出包括轮廓边界、重心、前景连通块、孔洞区域、面积和双轴截面。`min_area` 只过滤小区域统计。大于等于三段的连续截面会生成建议检查线，声明 `repeated` 后若未手写检查线会采用稳定的中间样本。人工检查线为 `{"axis":"x","at":56,"tolerance_px":1.5}`，表示固定 y=56 水平扫描。检查线应穿过有辨识力的区域。

只有给出 `projection`、`min_iou` 和 `max_edge_px` 的视图才参与量测。根据原图中的独立尺度、相机和定位点确定参数。无可靠尺度时可用预先约定的美术尺度并注明。把以最终枢轴为原点的 UE 厘米坐标写成列向量 `[X,Y,Z,1]`。

- 正交取景用 2×4 矩阵直接映射到像素。前两行线性部分的叉乘指向相机。例子正面横向每厘米 10 像素，中心在 (120,56)，向右为 +X，向下为 −Y。
- 透视取景用 3×4 矩阵得到 `[u,v,w]`，像素为 `[u/w,v/w]`。全部参与顶点应满足 w > 0，数值小者更近。
- `visible` 默认让其余部件参与遮挡，`isolated` 用于只有目标部件的图。整体剪影不能判断内部边界，需要给关键件单独的局部遮罩、不同方向或独立的几何探针。不要在看到偏差后自动缩放、裁切或移动相机。

## 4　让选择可复查

`analyze` 返回 `observations`、`decisions`、`research`、`limitations` 和 `incomplete`。根据图像观察确认 3D 形体 `traits`。程序按固定优先级选择组的 `form` 和首选构造，避免依赖录入顺序。

| 观察 | 选择 |
|---|---|
| assembly | 多件装配，单独保留各部件身份 |
| hollow | 壳体，按路径和截面变化选择扫掠、放样或带孔挤出 |
| curved_path | 沿路径扫掠 |
| double_curvature | 双向曲面或显式网格 |
| variable_section | 多截面放样 |
| constant_section | 直挤出 |
| primitive | 基本体，可在有依据时选择球、环等 |

`opening`、`recess` 和 `repeated` 补充局部约束。若需其他兼容几何类型，写 `method` 和 `reason`。声明孔洞或凹槽的挤出、放样还会检查对应构造。照片中的暗区可能只是凹面。只有单个方向、身份存疑或未观测到的局部，须填写 `uncertainty` 或补查。两个近似同向或反向的机位不会自动算作独立方向。

确认 `ready=true` 后，把 `binding` 放入 [配方](../examples/grille.asset.json) 的 `design.reference`，按配方目录调整 `file`。组 ID 必须与 `design.groups` 对应。锁值绑定研究记录、参考文件内容、提取结果、决策、投影和容差。证据变化后须说明变化、重新分析、复查。只有定性资料时保存研究记录，继续用设计探针和人工核对，不虚构像素精度。无绑定的旧配方不受影响。

## 5　定位误差并修正

普通档在发布前比较 UE 求值后的源几何。Hero 的 `asset graybox` 和 `asset build` 分别比较灰模和烘焙使用的游戏网格。按[灰模验收流程](asset-design.md)复看图片并提供实际观察记录。独立复查可使用已有的网格数据和一个尚不存在的输出目录。

```powershell
python -m alct reference check examples/grille.asset.json --mesh <mesh.json或source.json的路径> --output <新目录>
```

按 `reference.json` 中的组和视图检查失败位置。灰色为重合部分，橙色为缺失部分，青色为多出部分。轮廓距离包含内孔边界。总重合度、双向最大轮廓距离、孔数偏差和检查线段数与端点逐项判定，任一失败就不能通过。`max_hole_delta` 默认 0。比较整件和隔离图可区分遮挡与部件形状错误。

灰模失败不会产生可发布令牌。最终网格失败会在发布前停止。失败项的 `inspect` 给出优先检查位置。装配可见性检查失败时程序会追加一次隔离投影。隔离能通过时优先检查遮挡 `occlusion`，主检查仍按原装配结果判定。源形未通过时检查轮廓和视角 `shape`，只有成品未通过时检查局部倒角与减面 `finish`。这些是定位建议。源形失败报告还提供针对失败组的 `research` 查询计划，无隐式联网。

先核对来源和标定，再按失败区域调整源形状或精修设置，复跑所有视图。证据不足时定向补查。检查过程不会自动改动模型。相同输入和决策可以重放，单凭这些指标无法证明材质、隐藏面或真实尺寸准确。
