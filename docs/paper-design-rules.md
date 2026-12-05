# Paper Layout 的 AI 设计与审查方法

## 生成顺序

1. **锁定约束。** 摘出用户明确要求的区域、关键相邻关系、路线或时间目标，以及参考图里有尺度证据的边界。把不确定尺寸写入假设。使用项目角色数据。先保留用户指定的结构和流程，再在允许范围内调整拓扑与几何。
2. **画关系，再画形状。** 为每个区域定义空间功能和使用者。标出入口、主线终点、决策点、必经段和候选支路。从路径序列里找短路、孤立区域和伪分支。可选线路可以通过独立入口、绕开一段、提供观察位置或形成有效回环来成立，以需求决定分支数量。
3. **分配空间节拍。** 逐段决定玩家先看见什么、在哪里选择方向、何处转折及何处停留。用窄与宽、低与高、遮与露、室内与室外安排顺序。关键区给独特体量和可见地标，连接段服从节奏与功能。
4. **把空间做成可检验的几何。** 核对使用类型及真实净宽、净高、转角、标高、承托和第三人称视角。用受控门洞、隔墙、平台及功能性体量组织空间。地标需要实际构件。留白需要明确用途及几何支持，例如视线走廊、缓冲、停留或转向。灵活构件与稳定结构通过独立 ID 保持可调整。
5. **贯通白盒和验证。** 给每段路线留出实际地面与门洞。用真实长度和角色速度估时，停留单列。至少拟定一项可观察的 UE 试玩任务，并说明预期成功条件。纸面估算和几何抽样不能证明玩家已经走通。

## 灰盒交付标准

- **精度与细节。** 以真实厘米尺寸建空间和资产。可进入建筑要看得出外墙厚度、窗洞深度、门厅和分间。POI 的家具、设备和分隔要从用途出发，例如警局受理窗和拘留隔断、车行落地玻璃和展示布局、工厂工作台和板材周转空间。重点部位要有实体几何、清楚的轮廓和层次。
- **街道与场坪。** 用不同实体表达主街、人行带和院巷。检查转角、横断面和场坪四周，确保路面与原生地形或有承托的结构顶板衔接。停车位与倒车区采用同一完成面，坡度在接入段处理。坡地建筑检查低侧基础、挡土和门槛，保留地下空间及梯井。
- **可进入建筑。** 以同一坐标和标高表达外壳、真实门洞、楼板、分间、楼梯与平台。可进入公寓登记楼层、独立探索房间和从街面到室内的连接。关闭的房间按其使用意图表达。地标用门廊、功能平面或明确的结构来识别，公园按使用放置树阵、种植、游步道和停留位。
- **资产与车辆。** 先确认长宽高、局部轴和枢轴，再拆出演示用途所需的功能件。车辆分开车壳、轮拱、轮组和玻璃，左右轮以同一组轴距对齐，逐轮检查实际承托与轮拱净空。可碰撞件使用真实轮廓、通孔和斜面。
- **量化检查。** 新 AI 草案包含 `quality_checks`。优先为坡道两端、路肩、场坪角部、楼梯净空和每个车轮设置独立采样点。接地失败既可能是悬空，也可能是穿地。纸面检查通过后，在 UE 复查角色穿行、镜头、碰撞和实际帧率。

AI 从当前工作台获得[可编辑构件库](geometry-workflow.md#生成灰盒构件)。生成时优先复用符合实际尺寸的构件，也可按参考图建专用几何。独立复审会检查功能分区、真洞口和可见结构细节。多层建筑仍需设计楼梯、楼梯平台及接入路线，地形坡度与各支路交叉口也需在场地设计内解决。关卡任务、叙事事件、奖励和角色配置遵循用户授权。

## 审查六项

| ID | 观察什么 | 需要返修时提供 |
| --- | --- | --- |
| `brief` | 各必需区域、相邻关系、尺度与锁定内容是否符合需求和参考 | 缺失或被擅改的要求、区域 ID，以及保留或恢复的方法 |
| `flow` | 主线是否连续，决策点是否有实际选择，支路如何区别并回到流程 | 路线或连接 ID、绕行问题、需要改动的连接 |
| `massing` | 大小高低是否有层级，实体是否组织了通行、功能与留白 | 区域或结构 ID，说明该缩小什么、该用何种体量组织空间 |
| `wayfinding` | 从玩家进入方向出发，转角、门洞、框景或实体地标能否提示下一段 | 决策点 ID、遮挡或缺失提示、要调整的构件位置或视线 |
| `pacing` | 紧凑和开敞、观察与行进是否有变化，流程估时有没有项目依据 | 重复或节奏断裂的路段，建议调整压缩、展开或停留的位置 |
| `validation` | AGLS 或目标项目尺度能否追溯，楼梯与平台是否接合，外围是否有连续地面和围护，哪些通行、视线与镜头还要进 UE 测 | 要检查的对象／路线 ID，测法及可观察的通过条件 |

设计审查提出的是有据可核的纸面判断。用布局里的稳定 ID 和实际尺寸定位问题。看不到证据时指出缺项。地标说明不能替代实体位置，路线上画了线不能替代地面与净空。可量化项由程序按项目尺度重算。

## 来源

- 项目《AI 关卡白盒开工指南》§1、§2、§6–11 和《AGLS 关卡 Layout 标准尺寸》§1–3、§5、§8。
- 项目森林教堂尺度与验证案例，见 `Blockout/ForestChurchGuide/02_metrics.md`、`06_validation.md`。
- [Level Design Skill](https://github.com/gamedev-skills/awesome-gamedev-agent-skills/blob/main/skills/disciplines/level-design/SKILL.md)。
- [The Level Design Book · Layout](https://book.leveldesignbook.com/process/layout)、[Flow](https://book.leveldesignbook.com/process/layout/flow)、[Critical Path](https://book.leveldesignbook.com/process/layout/criticalpath)、[Massing](https://book.leveldesignbook.com/process/blockout/massing)、[Composition](https://book.leveldesignbook.com/process/blockout/massing/composition)、[Pacing](https://book.leveldesignbook.com/process/preproduction/pacing)。
- [GDC · Invisible Intuition](https://gdcvault.com/play/1025529/Level-Design-Workshop-Invisible-Intuition)、[Epic · Level Blockout](https://dev.epicgames.com/documentation/en-us/unreal-engine/designer-01-project-setup-and-level-blockout-in-unreal-engine)、[Valve · Approach to Playtesting](https://gdcvault.com/play/1566/Valve-s-Approach-to-Playtesting)。
