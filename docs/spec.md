# UE5 AI Level Construction Toolkit 开发规格

状态：开发前规格，未实现、未验证。项目简称 ALCT。本文供 Codex 从零实现；实际工程约束优先于本文中的默认假设。先完成 Phase 0 的技术验证，再逐阶段实现，不要一次性构建完整框架。

## 1. 目标与边界

将模糊关卡需求转成可审查、可持久化、可增量施工的 `LevelPlan`，由 AI 选择 Landscape、已有资产、参数化 Mesh、道路或组合方式；由确定性代码负责空间求解、构建和验证。输出应可在 UE Editor 中继续编辑并保存。首个端到端示例是森林地形、贯穿道路、不同高度的几个营地及连接关系。

原则：AI first、Native first、轻量、可组合、保护人工内容、增量更新。Mesh 和生成的地形是计划的产物，计划和参数才是可追溯源数据。不要内置模型、依赖特定厂商，或把编辑器鼠标自动化作为核心接口。

## 2. 环境与输入

- 用户需提供：UE5 安装与精确版本、操作系统及编译工具链、可编译的测试 `.uproject`、目标地图或允许创建的测试地图、可用资产路径和许可、源代码管理方式、构建/运行权限。版本未给定时以项目实际版本为准；不要宣称跨版本兼容。
- Phase 0 检测 C++ Editor 插件、Geometry Framework/Dynamic Mesh、Landscape 编辑接口、Automation Tests、Python/commandlet 能力及实际模块依赖；PCG、Navigation、Landscape Patch、Spline 特殊层仅在项目启用且版本验证后使用。记录每项可用性和替代方案。不可用时返回 `UNSUPPORTED_CAPABILITY`，不得静默切换为破坏性方法。
- 输入包括自然语言 brief、地图边界/坐标系、玩家移动和坡度等约束、资产清单、已有世界摘要、保护区域及种子。缺项采用显式默认并记录为假设；关键约束冲突或不可恢复的权限不明确时停止并报告。
- 本规格中的世界坐标统一使用 UE 左手坐标系，距离单位厘米、角度度；坡度为 `abs(dz)/horizontal_distance`，例如 `0.12` 是 12%。导入米制 brief 时显式转换。示例数值不是设计要求。

## 3. 总体架构

```text
Brief + 世界摘要 -> Agent Skill -> LevelPlan -> validate/solve -> ChangeSet
   -> preview/diff -> apply -> UE Editor World -> verify -> report
                                     |                  |
                              Plan Store / revision / provenance
CLI --------------------------> Editor Bridge --> Editor Subsystem
可选 MCP adapter --------------> 同一 CLI/服务协议
```

- `Agent Skill`：发现能力，读取摘要，提出假设和规划，按策略选工具，批量提交，检查结果；不逐顶点建模。
- `Core`：版本化数据、校验、依赖图、差异、确定性 solver；与具体 AI 无关。
- `Editor Plugin`：C++ Editor 模块管理世界查询、事务、地形、几何、资产、保存与验证。数据组件与 `UDynamicMeshComponent` 分离；候选底层 `FDynamicMesh3`，以版本探针确认。
- `Editor Bridge`：本地 CLI 到已打开编辑器的受控连接，或用于自动化的 commandlet；优先选择 Phase 0 可在目标版本可靠实现的方式。只监听本机，明确鉴权或本机访问限制；不执行任意代码。未连接时清晰报错，不启动隐式修改。
- `Plan Store`：计划、修订、对象映射、生成指纹与作业报告随项目保存并纳入版本控制。可生成资源与临时缓存分开。UE 对象修改及提交在主线程；仅对独立数据进行后台计算。

## 4. 最小接口与执行契约

实现一个 CLI `alct` 和简短 Skill，MCP 不作为 MVP 前置。CLI 输入 JSON 文件或 stdin，stdout 输出单个 JSON envelope，日志走 stderr。主要命令：

| 命令 | 职责 |
|---|---|
| `capabilities` | 返回版本、支持操作及限制 |
| `inspect` | 区域/过滤器查询，默认摘要，支持分页与细节按需读取 |
| `plan validate` | 校验 schema、引用、约束、权限，不修改世界 |
| `plan solve` | 生成可复现的 `ChangeSet`、冲突及成本估计，不修改世界 |
| `preview` | 输出对象、地形影响范围、资源变化和风险摘要，不写世界 |
| `apply` | 以明确的 plan revision 和 world fingerprint 提交批次 |
| `verify` | 查询几何、道路坡度、碰撞、连通性和保护规则结果 |
| `job status` | 长作业进度与最终报告 |

示例：`alct plan solve --file plan.json --output changes.json`；`alct apply --file changes.json --expected-revision 3 --request-id run-001`。统一响应：`{"ok":true,"request_id":"run-001","revision":4,"data":{},"warnings":[],"errors":[]}`；失败时 `ok=false`、非零退出码，错误包含 `code`, `message`, `object_id`, `remediation`。大结果返回摘要和分页 cursor，不返回顶点数组。`request_id` 去重，同一 ID 不同内容报错；旧 revision 或世界指纹变化报 `STALE_STATE`。重复执行相同请求不得重复生成。

`apply` 先完整预检，使用 Editor transaction 和分阶段临时结果；提交前再次检查保护与 revision。失败应回滚可回滚操作并报告任何无法回滚的文件/资源，不能声称跨文件原子性；保存前生成可恢复检查点。取消时停止后续步骤，报告已完成步骤。大型任务分区提交并在报告中列出边界。预览不构成修改授权或安全验证的替代。

可选 MCP 仅包装上述相同命令和 JSON，优先使用少量 `inspect`, `plan`, `execute`, `verify` 工具；不复制业务逻辑或提供任意 shell。Skill 指导先读 capabilities 和摘要，形成可验证假设，局部查询，批处理，先预览，再应用与复核；失败后按错误修订，不盲目重复。

## 5. 数据模型与示例

规范采用版本化 JSON，正式实现须提供 JSON Schema、示例及迁移器。所有持久对象使用稳定 UUID；`alias` 仅供短引用且在计划内唯一。引用逻辑对象/anchor，不引用不稳定的顶点或面 ID。以下为最小示例，坐标均为 cm；示例默认值仅供验收：

```json
{
  "schema_version": "1.0", "plan_id": "forest-demo", "revision": 1,
  "world": {"map": "/Game/Maps/ALCT_Test", "bounds_cm": [0,0,60000,60000], "seed": 42},
  "assumptions": ["三处营地，最大道路坡度 12%"],
  "regions": [
    {"id":"camp-a", "role":"entrance", "center_cm":[5000,5000,1000], "radius_cm":2000},
    {"id":"camp-b", "role":"crossroads", "center_cm":[30000,30000,3500], "radius_cm":2500},
    {"id":"camp-c", "role":"overlook", "center_cm":[52000,52000,7000], "radius_cm":2000}
  ],
  "terrain_ops": [{"id":"base", "kind":"height_trend", "from_cm":1000, "to_cm":7000}],
  "roads": [{"id":"road-ab", "from":"camp-a", "to":"camp-b", "width_cm":600, "max_grade":0.12, "avoid_protected":true},
            {"id":"road-bc", "from":"camp-b", "to":"camp-c", "width_cm":600, "max_grade":0.12, "avoid_protected":true}],
  "protection": {"default_external":"protected", "clearance_cm":200},
  "assets": [], "constraints": [{"kind":"elevation_order", "ids":["camp-a","camp-b","camp-c"]}]
}
```

必需 schema：`LevelPlan`（意图、假设、区域、连接、操作、约束）；`ShapeGraph`（节点 ID、类型、参数、输入依赖、局部 transform、anchors）；`ChangeSet`（base revision、world fingerprint、排序操作、影响范围、来源、预期结果）；`WorldObject`（稳定标识、类型、bounds、来源、保护状态、加载状态）；`JobReport`（状态、变更、警告、指标、失败与恢复信息）。允许拒绝未知主版本；新增字段向后兼容，迁移需保留旧文件和测试。检测循环引用、重复 ID、无效范围、非有限数及缺失对象。

## 6. 几何与对象组织

默认先复用项目资产；基础形体优先 direct geometry：box、ramp、stairs、polygon extrusion，后续增加 sweep、boolean、控制点形变。每个参数定义范围、坐标约定、anchor 和碰撞策略；不合法或自相交轮廓应返回诊断。生成 Mesh 是缓存，计划保留源参数；人工直接编辑生成 Mesh 后标记为冲突，不反推参数。烘焙为 Static Mesh 是显式操作，并说明后续参数编辑的限制。

SDF 为后续阶段：限定体积、分辨率、内存和三角形预算；支持 primitive、union/subtract、smooth union 与表面提取，提供碰撞和失败处理。适用于岩石、洞穴等有机形状；精确墙体和锐边优先 direct。Landscape 是高度场，无法表达悬空/同 XY 多层；洞口需经版本验证的 visibility 支持，内部用 Mesh，不能默默挖穿地形。

以可独立编辑、复用、流送和有意义的语义单元拆 Actor；不要每个三角形或每棵树一个 Actor。重复构件使用共享资产和适当实例化；局部独特部分保留独立源参数。每个生成对象记录 `plan_id`, `object_id`, `revision`, `generator_version`, `source_hash` 和 ownership；重生成只影响依赖图中 dirty 的对象。transform 修改不应触发拓扑重建；碰撞和导航按批次延迟更新。引用改变、资源手工改动或所有权不明时报告冲突。

### AI 主导的烘焙与碰撞工作流

设计师主要用自然语言提出修改，AI 默认维护 ShapeGraph，生成预览并在施工批次中烘焙 Static Mesh；保留源参数、生成版本、资产路径、指纹与引用关系，后续通过修改源参数重新生成网格及碰撞。更新前检查手工编辑与资产所有权；冲突时停止覆盖并报告。共享资产更新影响所有引用，单实例改动需先创建独立资产并仅重定向目标引用。保留人工通过 UE 编辑器编辑源参数或 Static Mesh 的可选入口，不要求设计师手工建模；直接修改烘焙网格不可自动反推参数，标记冲突并保留人工内容。

烘焙时依据生成形状建立碰撞：简单物件使用简单形状，不规则物件可使用多个凸包，洞穴等静态复杂结构可按需使用网格碰撞。自动选择须可覆盖，记录模式和预算；complex-as-simple 的物件不能自身进行物理模拟，具体版本和用途须验证。洞口和通道必须检查玩家胶囊净空，碰撞生成失败或未验证时报告而非标记通过。预览低精度、最终分辨率与碰撞预算分开，按需更新局部；测量重烘焙时间、三角形数、碰撞成本及运行帧率。验收覆盖烘焙后保存重载、AI 修改后重烘焙、共享与单实例修改、人工编辑冲突、洞口可通行及碰撞失败恢复。

## 7. Landscape 与道路

Landscape 采用编辑层并先做版本兼容验证：人工层保持其源数据，ALCT 拥有独立命名层和记录，层次、混合及 spline 特殊层行为由测试地图验证。支持区域化 `raise`, `carve`, `flatten`, `noise`, `grade`；每项记录影响 bounds、falloff、seed 和依赖。重建仅更新 ALCT 自有区域/层，不清除其他层；检查最终合成地形对人工资产的影响。目标图未启用必要层或无法安全修改时停止并报告，不自动转换已有 Landscape。

Road solver 输入端点/anchor、宽度、最大纵坡、地形样本、避让和区域边界。先做高差/最大坡度的理论路径长度下界检查，再通过有界网格或等效搜索考虑坡度、挖填、转弯及障碍成本；平滑后重新密集采样验证坡度、曲率、边界及保护区。不可行时报告约束、最接近结果及可调整选项，不能输出超约束路线作为成功。道路 spline、路面与地形 grade 分开；交叉路口和营地平台需检测冲突。桥梁/隧道只作为后续候选并明确报告，不自动替代不满足的要求。

## 8. 世界感知与保护

`inspect` 查询地图范围、Landscape、Actor bounds、类型、标签、资产引用、层与加载状态；支持区域、类别、保护状态、分页。World Partition 未加载区域必须通过可靠的 actor descriptor 获取足够信息；不能确定时标记 `unknown`，阻止可能影响该区域的写入，不能当作空地。

默认所有非 ALCT 生成的 Actor、外部资产、未知所有权对象及人工地形源层均受保护。包括其 bounds 加安全间距、地基、道路通行及地形合成变化；检测不了实际影响时保守拒绝。ALCT 不移动、删除、覆盖或重命名外部对象。明确授权的例外必须指定对象、操作、范围和 revision，写入审计报告；不要以一个全局布尔值解除保护。空间查询可返回遮挡、重叠、净空和地面采样；可达性依赖项目导航与玩家能力配置，缺少数据则返回 `unknown`，不可视为通过。

## 9. 持久化与增量

每次成功提交生成新 revision 和变更报告，保存输入计划、依赖关系、对象映射、种子、生成器版本、世界指纹和验证结果。`solve` 比较新旧计划，计算受影响区域和传递依赖；例如营地抬高仅重求其平台及连接道路，并检查邻域。冲突时显示人工修改与计划变更，停止覆盖。编辑器重启后可恢复对象映射；删除、复制、重命名、外部修改及 Undo/Redo 均须被检测。结果可重复性的保证限于同一引擎/插件版本、输入、seed 和确定性设置，并以容差验证。

## 10. 阶段与验收

0. **探针**：在目标 UE 工程编译最小 Editor 插件，验证 bridge、世界访问、Landscape 层读写、几何、事务与保存/重载；产出兼容矩阵和限制。任何核心能力失败时调整实现方案并保留保护规则。
1. **闭环**：CLI、Skill、schema、计划存储、inspect、preview、批量 apply、基础几何及持久化；房间、楼梯、平台和门洞白盒可修改、撤销、重载；外部 Actor 不变。
2. **地形和道路**：自有 Landscape 层、平台与道路求解、碰撞保护、区域增量；森林示例具备三个不同高度营地和两条连接道路，验证最大坡度与不触碰受保护对象。
3. **复用与规模**：资产目录、实例化、dirty graph、分区查询、JobReport 和基准测试；局部改动不重建无关对象。可选对接已有 PCG graph，不实现完整 PCG。
4. **扩展**：SDF、sweep、复杂布尔、更多 solver、烘焙和可选 MCP，逐项通过兼容性与预算测试后启用。

每阶段交付源码、安装/运行说明、schema、样例、自动化测试和已知限制；未完成的功能显式标记，禁止用空实现冒充成功。

## 11. 测试与可量化目标

- 单元：schema/迁移、坐标单位、循环与无效输入、seed、依赖传播、坡度、搜索不可行、几何退化、批次幂等与冲突。
- 编辑器集成：生成/修改/撤销/保存重载、人工 Actor 与人工层保护、合成地形对地基影响、失联/取消/部分失败恢复、旧 revision、未加载分区、重复资源和手工编辑冲突。
- 端到端：以森林 brief 创建计划，记录假设；完成预览、应用和验证；抬高 camp-c 后验证依赖道路重求、坡度及其余区域不变；人为加入保护物后验证避让或明确失败。检查导航时注明玩家参数及数据来源。
- 基准为待实测的初始目标，不是承诺：固定硬件、UE 版本、地图大小、采样分辨率和冷热缓存；记录 p50/p95、峰值内存、帧阻塞、对象数、重建范围、调用次数及实际 tokenizer 统计。目标：默认摘要 ≤ 2,000 tokens；局部增量一次批处理通常 ≤ 5 次工具调用；典型单次摘要查询 p95 < 2 秒，100 个简单对象批量构建 p95 < 30 秒，600m 方形测试地图局部道路求解 p95 < 30 秒。明确模型/tokenizer、测量方法与输入输出分别统计；无法达到时记录瓶颈和修订目标，不牺牲保护或正确性。

## 12. 假设、风险与范围外

默认在编辑器离线制作而非运行时生成；已有测试工程、备份和版本控制。资产可用性、UE 内部 API 稳定性、Landscape 层合成、World Partition 查询、布尔质量及大地图内存均需 Phase 0 实证。视觉质量、关卡节奏和玩家体验不能由几何验证证明，需人工试玩；截图反馈可选且按需。

首版不实现通用 UE 自动化、完整美术资产制作、任意 Mesh 逆向参数化、复杂洞穴/桥梁自动设计、完整 PCG、多人协作合并、运行时流送系统或全自动发布。MCP、SDF 和自定义编辑器 UI 均非 MVP 前提。任何超出当前能力的需求应返回明确限制及下一步，而不是静默生成近似结果。
