# Paper Layout 的 AI 设计与审查方法

## 生成顺序

1. **锁定约束。** 摘出用户明确要求的区域、关键相邻关系、路线或时间目标，以及参考图里有尺度证据的边界。把不确定尺寸写入假设。使用项目角色数据。先保留用户指定的结构和流程，再在允许范围内调整拓扑与几何。
2. **画关系，再画形状。** 为每个区域定义空间功能和使用者。标出入口、主线终点、决策点、必经段和候选支路。从路径序列里找短路、孤立区域和伪分支。可选线路可以通过独立入口、绕开一段、提供观察位置或形成有效回环来成立，以需求决定分支数量。
3. **分配空间节拍。** 逐段决定玩家先看见什么、在哪里选择方向、何处转折及何处停留。用窄与宽、低与高、遮与露、室内与室外安排顺序。关键区给独特体量和可见地标，连接段服从节奏与功能。
4. **把空间做成可检验的几何。** 核对使用类型及真实净宽、净高、转角、标高、承托和第三人称视角。用受控门洞、隔墙、平台及功能性体量组织空间。地标需要实际构件。留白需要明确用途及几何支持，例如视线走廊、缓冲、停留或转向。灵活构件与稳定结构通过独立 ID 保持可调整。
5. **贯通白盒和验证。** 给每段路线留出实际地面与门洞。用真实长度和角色速度估时，停留单列。至少拟定一项可观察的 UE 试玩任务，并说明预期成功条件。纸面估算和几何抽样不能证明玩家已经走通。

## 灰盒交付标准

房间接入封闭连廊时，在所属连接的 `wall_junctions` 数组中为每个完好门口或转角记录一项。例如

```json
{"left":["shell/jamb_l:y-","hall/side_l:x-"], "right":["shell/jamb_r:y+","hall/side_r:x-"]}
```

每侧第一项指向房间门侧墙或上一段墙，第二项指向相接的连廊侧墙。引用末尾是构件局部坐标的轴与端点。使用独立的竖直箱形墙段，把端点放在设计交点附近。ALCT 根据两段墙的实际侧面求交，斜向入口也按实际交角裁切。相邻转角可引用同一构件的另一端。平行延续的墙段可有不同厚度，通道内侧面需要对齐。开放边和剧情破口保留为自由端。

保存的草案保留源墙尺寸和端点关系。修改墙厚或朝向后，预览和施工重新生成同 ID 的挤出墙。审查回传每处接口的连接 ID、实际净宽、共同围护高度和最大端面偏差。缺一侧引用、引用错误、墙端脱接或净空不足会阻止编译。导入旧草案时可逐个连接补充关系。

- **精度与细节。** 以真实厘米尺寸建空间和资产。按照空间用途建实体边界、隔断、设备或功能构件。重点部位要有清楚的轮廓和层次。
- **地面与开口。** 检查不同标高和坡面间的承托与衔接。为需要通行的位置保留真实洞口，按同一空间基准布置楼梯、平台和接入路线。
- **可见表面接缝。** 一处外露面由一层几何表达。检查楼板边缘与墙面、山墙与压边、墙脚与台基、道路与人行道、铺面与地形的共面和近共面投影重叠。优先收短墙内楼板、裁掉被上层覆盖的铺面、按实际构造设置饰面的凸出或凹入。允许隐藏在实体内的构造搭接，保留外轮廓、门窗洞口、完成面标高和通行承托。修后记录构件 ID、重叠面积与面间距，并在 UE 用斜向镜头近看、远看和移动复查。
- **可编辑结构。** 先确认长宽高、局部轴和枢轴，再按部件的实际用途、装配关系和编辑需求组织几何。可碰撞件使用与功能相符的轮廓、通孔或斜面。
- **量化检查。** 新 AI 草案包含 `quality_checks`。为预期的接触面、坡度变化、边缘接缝和狭窄通行位置挑选有代表性的采样点。纸面检查通过后，在 UE 复查角色穿行、镜头、碰撞和实际帧率。

作者入口按所选任务配置补充场景规则，直接输出可编辑结构和组件。物体的组成和细节取自本次需求、参考图和编辑目标。独立复审检查所需功能、真实几何和通行证据。关卡任务、叙事事件、奖励和角色配置遵循用户授权。

## 城市街区的道路与建筑

- **先审查路网和地块。** 按地形、道路等级、实际目的地和出入口划定车道、人行道、服务通道与建筑轮廓。按真实地面和通行权限检查每条连接。核对道路尽头、交叉口、门洞和地块边界。
- **分别检查相邻入口。** 沿各自路线依次核对临街接入、等候区、楼梯或坡道、上下平台和门前净空。相邻的上行入口与下沉入口应有各自可用的落脚区，护墙、楼梯、门扇、立柱和车道不得侵入对方的通行范围。审查时量轮廓、标高和实际净空，并核对路线在地面及平台上的连续承托。
- **分开规划路线与施工分组。** 按需要用 `ue_actor_groups` 将同一主路、支路或相关铺面合为 UE Actor。保留源部件 ID，按材质和碰撞需求检查构建预览。在 UE 试玩中复核转弯、会车、坡脚和镜头遮挡。纸面轨迹和合批结果各自提供不同证据。

街区规划的证据记录与白盒验证方法随源码提供。[Open World City Planner 审查规则](references/open-world-city-planner/review-rubric.md) · [移动白盒验证](references/open-world-city-planner/whitebox-validation.md)

## 审查六项

| ID | 观察什么 | 需要返修时提供 |
| --- | --- | --- |
| `brief` | 各必需区域、相邻关系、尺度与锁定内容是否符合需求和参考 | 缺失或被擅改的要求、区域 ID，以及保留或恢复的方法 |
| `flow` | 主线是否连续，决策点是否有实际选择，支路如何区别并回到流程 | 路线或连接 ID、绕行问题、需要改动的连接 |
| `massing` | 大小高低是否有层级，实体是否组织了通行、功能与留白 | 区域或结构 ID，说明该缩小什么、该用何种体量组织空间 |
| `wayfinding` | 从玩家进入方向出发，转角、门洞、框景或实体地标能否提示下一段 | 决策点 ID、遮挡或缺失提示、要调整的构件位置或视线 |
| `pacing` | 紧凑和开敞、观察与行进是否有变化，流程估时有没有项目依据 | 重复或节奏断裂的路段，建议调整压缩、展开或停留的位置 |
| `validation` | 目标项目尺度能否追溯，预期通行和围护是否连续，外露墙面与铺面有无同向近共面重叠 | 要检查的构件／路线 ID，纸面测法与 UE 近远视角、通行和碰撞的通过条件 |

设计审查提出的是有据可核的纸面判断。用布局里的稳定 ID 和实际尺寸定位问题。看不到证据时指出缺项。地标说明不能替代实体位置，路线上画了线不能替代地面与净空。可量化项由程序按项目尺度重算。

## 来源

- 项目《AI 关卡白盒开工指南》§1、§2、§6–11 和《AGLS 关卡 Layout 标准尺寸》§1–3、§5、§8。
- 项目森林教堂尺度与验证案例，见 `Blockout/ForestChurchGuide/02_metrics.md`、`06_validation.md`。
- [Level Design Skill](https://github.com/gamedev-skills/awesome-gamedev-agent-skills/blob/main/skills/disciplines/level-design/SKILL.md)。
- [The Level Design Book · Layout](https://book.leveldesignbook.com/process/layout)、[Flow](https://book.leveldesignbook.com/process/layout/flow)、[Critical Path](https://book.leveldesignbook.com/process/layout/criticalpath)、[Massing](https://book.leveldesignbook.com/process/blockout/massing)、[Composition](https://book.leveldesignbook.com/process/blockout/massing/composition)、[Pacing](https://book.leveldesignbook.com/process/preproduction/pacing)。
- [GDC · Invisible Intuition](https://gdcvault.com/play/1025529/Level-Design-Workshop-Invisible-Intuition)、[Epic · Level Blockout](https://dev.epicgames.com/documentation/en-us/unreal-engine/designer-01-project-setup-and-level-blockout-in-unreal-engine)、[Valve · Approach to Playtesting](https://gdcvault.com/play/1566/Valve-s-Approach-to-Playtesting)。
