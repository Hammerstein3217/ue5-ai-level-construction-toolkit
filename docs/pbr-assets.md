# ALCT 场景风格、单件资产与 UE 大纲

在仓库根目录运行 `python3 -m alct_layout --offline`。打开现有草案或导入关卡快照，必要时加一张玩家视角的截图。保持「制作模式」与「现有场景风格」均为自动，填写需求，选择「生成布局」「AI 修改」或「生成单件资产 · GLB」。AI 功能需要已登录的 Codex CLI。指定样车、导出原稿和重建清单可在没有 UE 和 Codex CLI 的环境运行。

## 先看已有场景，再决定精度

| 当前输入 | 应选的制作模式 | 生产重点 |
| --- | --- | --- |
| 白盒里验证停车位间距、转角、视线 | 场景模式 `scene` | 保留尺寸、轮廓、支撑、开口与操作空间 |
| 近距离检查一台仪表，风格化美术 | 精制资产模式 `asset` | 保持美术语言，补齐表圈、内退、支座与接缝 |
| 写实 PBR 车库里摆一排背景车辆 | 精制资产模式 `asset` | 维持邻近资产的曲面和材质表现，重复放置时共享网格 |
| 只读到网格名称和材质路径 | 提示风格待确认，按用途选档 | 可补充场景截图，或手动指定场景风格 |

「AI 自动选择」只负责决策。工作台先报告场景风格、制作模式、可观察的依据和重点部位，再生成几何。场景判为写实 PBR 时，即使选择了场景模式也会提高精度并提醒。若误判了风格，可在「现有场景风格」纠正。单个材质的名称、路径或单件写实道具不能独自证明全场景风格。

新生成可以参考当前草案或已打开的 Actor 快照。快照只抽样已载入的资产，工作台不会自行打开或截取 UE 视口。修改和局部细化以当前草案为准。新草案将判断保存在 `design_choice`，单件结果写入同名清单字段。既有场景确认的 PBR 风格会在自动模式下沿用。精制模式对合格的布局候选追加局部细化和通行检查，保留原有库实例。不会自动重做整张旧地图。

可直接试用这条需求。

> 现有地下车库为写实 PBR。制作一辆停放的原创双门 GT 轿跑，铜红漆，玩家能靠近观察，车门和车轮不需要独立转动。重复摆放时共用一个静态网格。

工作台会下载包含 GLB、清单和 Geometry 批次的 ZIP。制作其他物体时 AI 按实际用途拆件、定义局部形体和转轴。轿跑生成器是可选的专用示例，普通几何生成的其他物体需逐件检查造型。工作台视口用于结构和尺度检查，材质效果请查看导出的 GLB 或在 UE 内复核。

## 离线复现星芒 GT

在当前分支根目录运行，Windows 可将 python3 换为 py -3.11。

```sh
python3 -m alct asset --tourer --output Aster-GT.glb
python3 -m alct asset --tourer --moving --output Aster-GT-Moving.glb
python3 -m alct asset --tourer --mode scene --output Aster-GT-Scene.glb
```

| 版本 | 三角形 | UE 计划 Actor / 网格组件 | 独立网格 | 材质分区合计 | GLB 字节数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 精制静态 | 103,136 | 1 / 1 | 1 | 9 | 2,959,528 |
| 精制带轴心 | 103,136 | 1 / 7 | 5 | 32 | 2,220,324 |
| 场景静态 | 35,904 | 1 / 1 | 1 | 9 | 1,003,860 |

静态车适合重复摆放。带轴心版本把两扇门、四个轮组挂在同一主体下，同侧前后轮共享网格，保留各自的旋转中心。仅统计独立网格时为 79,336 个三角形。源部件通过清单的 `parts` 对应节点、材质分区与三角形区间。两个精制版本均可追溯到 141 个源部位 ID。生成的网格按内容指纹复用。场景静态版是另一份可独立选用的资产，当前没有自动切换 UE LOD。

一个 Actor 仍可能有多个组件和材质分区。上述字节数仅计 GLB 文件，不能推算 UE 的显存、帧率或绘制调用数。带轴心版的存储节省来自轮组复用，同时有更多分区。

## 自定义资产和可复现构建

```sh
python3 -m alct asset --brief "一台带铰链检修盖的潮位记录仪，玩家可在半米处观察" --layout harbor.paper.json --output gauge.glb
python3 -m alct asset --layout harbor.paper.json --structure meter --output meter.glb
python3 -m alct asset --manifest Aster-GT-Moving.manifest.json --output verified/GT.glb
```

- 第一行需要本地 Codex CLI。已有草案可选，另可传 `--style pbr`、`--style stylized` 或 `--style blockout`。单件写实 PBR 请求若只生成无材质参数的普通形体，会报告失败。
- 第二行要求草案含指定结构，按原稿局部坐标打包可编辑几何，保留原有精度。也可在工作台选结构后点「导出此结构 · GLB」。工程内静态资产需从原工程读取，不能把预览包围盒当作模型导出。
- 第三行按清单重建并校验 GLB 的 SHA-256，不再调用 AI。使用同一版 ALCT。涉及墙端自动收口时请保留完整原稿，若重建结果不一致会在写入前停止。
- 在结构上启用 `single_actor:true`，给活动件设置结构局部厘米坐标 `pivots_cm` 和组件 `joint`。同一活动部位可由多片几何组成。主体至少保留一件固定几何。可用 `--no-moving` 将可编辑源件导出为静态版本。对已有手工修改的子物体需先完成合并检查。
- 组件的 `color_hex` 配合可选的 `pbr` 字段，支持 0 到 1 的 `metal`、`rough`、`coat`、`emission`。工程材质可用 `material_path` 替代这组参数。GLB 只记录工程材质路径和预览色，无法随文件带走 UE 着色器。

## 在 Windows 上接入 UE

先按 README 设置 `$Python`、`$Project` 和 `$Editor`。将下载的资产包解压，在本分支根目录运行下方命令，清单路径换成解压后的实际位置。

```powershell
& $Python -m alct asset --manifest .\Aster-GT-Moving.manifest.json --output .\verified\GT.glb --bake --project $Project --editor $Editor
& $Python -m alct_layout --project $Project --editor $Editor --port 8765
```

1. 先在测试工程使用。加上 `--bake` 会写入工程内容目录 `/Game/ALCT/Generated/Assemblies` 和 ALCT 资产库，保持 Level 不变。省略时只生成离线文件。
2. 在资产库摆放「星芒 GT」。点击「预览构建」核对单件 Actor、网格组件、材质分区和关卡总数，确认目标关卡后构建。批次 JSON 仅引用已烘焙路径，限对应工程和匹配修订。直接把 GLB 拖进 UE 会经过独立的导入流程。
3. 在大纲查看车名和分类。检查车轮接地、门缝、灯光与反射，手动转动门和车轮检查轴心。重新打开地图检查挂接和组件数量。复制多辆车核对网格路径和独立变换，再测题材对应的镜头距离、绘制调用和显存。

当前样车为程序化外观模型，使用曲面、顶点法线、UV0 和标量 PBR 材质。GLB 支持清漆扩展，UE 默认材质通过粗糙度近似清漆，可换用项目材质。车窗为深色不透明材质，尚无完整内饰、独立烘焙贴图、车辆物理、驾驶逻辑或开门动画。活动轴心只提供变换基础。UE 烘焙、碰撞、实时观感与重载仍待引擎实测。

## 接口和回归

`POST /api/author` 和 `POST /api/design-prop` 接受 `brief`、可选的 `attachment`、`detail_level`（默认 `auto`，可选 `scene` 或 `asset`）和 `scene_style`。新生成可附 `style_context`，支持 Paper 草案或 `alct.level-actors.v1` 快照。使用工作台原有请求头，轮询任务获取提示。单件响应包括 `filename`、Base64 编码的 `zip`、`stats` 与 `notice`。`POST /api/export-prop` 传 `layout` 和 `structure` 可直接导出原稿。

运行 `python3 -m unittest discover -s tests -q` 和 `node --test tests/*.test.js`。AI 测试用预设响应验证判定顺序、PBR 优先、资料不足提醒和不合格输出拦截。几何、GLB 编码、HTTP、内容复用和构建计划使用真实代码。
