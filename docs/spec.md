# ALCT — 面向 AI 的 UE5 几何编辑内核
> Geometry-first development specification · 2026-12-03
>
> 状态：新版目标规格，供 Codex 审计现有实现并增量开发。本文不是已实现功能清单。旧版以 LevelPlan/关卡规划为核心的规格由本文取代；旧实现、测试和历史资料应保留，直到完成兼容性评估。

## 1. 产品定位

ALCT (AI Level Construction Toolkit) 是为 AI 提供的 UE5 白盒几何编辑工具，可理解为具有自由造型能力的 AI 版 UE BSP。调用方负责决定做什么，ALCT 负责将数据化几何指令准确、高效、可重复地转换为 UE 场景中的可用对象。

核心目标：
- 能创建、编辑任意常见白盒结构、物件与地形，而非只能创建立方体或依赖图片轮廓重建。
- 形态是持久化、可查询、可局部修改的数据。参数、表达式、控制点及显式拓扑均可作为源数据；最终 Mesh、碰撞和高度图是计算结果，而不是 AI 每次都要读写的原始三角面列表。
- 支持从简单形状到复杂异形的连续编辑：曲面、截面、扫掠、放样、形变、布尔、自由拓扑与地形操作可组合。
- 调用方可以自由决定构件边界，创建、组织、实例化、复制、组合或分离对象。ALCT 不自行进行语义拆件，也不默认将多个对象合成一体网格。
- 优先减少端到端延迟、调用次数、上下文和错误重试，而不是单纯追求最短文本。简单操作必须简单，复杂操作才加载详细协议。
- 与人工放置的 UE Actor、Static Mesh、Blueprint、Landscape 等共存；可感知、引用和进行空间查询，默认不修改外部内容。
- 不要求设计师手工编辑 AI 创建的顶点；不以复杂人类建模 UI 为目标。

明确不属于核心：关卡规划、LevelPlan 生成、玩法决策、营地选址、道路自动寻路、物体识别、参考图重建、类别模板、自动语义拆件、自动资产匹配、PCG 场景设计策略。上层 Agent/Skill 可以使用 ALCT 完成这些任务。现有相关能力如果仍有价值，保留为独立消费者或可选扩展，不作为几何编辑的必经路径。

## 2. Codex 接手前置工作

先审计仓库，而非从零重写：
1. 阅读当前 README、源码、测试、CLI 协议、已有 UE 桥接/插件及实验记录（若存在）。记录实际可运行的功能、存储位置、接口和缺口，不依据旧规格推断已实现。
2. 确认目标 UE5 精确版本、操作系统、C++ 工具链、测试 .uproject、可创建的测试地图、插件安装路径、构建/运行权限以及备份方式；从项目配置或用户取得缺失信息，不擅自锁版本。
3. 在独立测试地图验证 Editor 插件、Geometry Core/Framework、Dynamic Mesh、Mesh 布尔及生成器、Landscape 读写与编辑层、事务、碰撞、保存重载和现有 Bridge。候选 API 包括 FDynamicMesh3、UDynamicMeshComponent、Geometry Script、FMeshBoolean、FMarchingCubes、FLandscapeEditDataInterface；以目标版本编译结果为准，不假定所有 API 均可用。
4. 产出 capability matrix：已有/需修改/待开发/不支持、测试证据、模块依赖、迁移策略。保留可工作的功能和测试；未经验证不要删除旧接口或覆盖现有资产。
5. 优先打通最小数据化创建→查询→局部编辑→保存重载闭环，随后再扩展几何表达能力。禁止先建设大型 Agent 框架。

## 3. 架构

```text
Upper-layer AI / external Skill / custom tool
         | explicit geometry commands, no business semantics
CLI (primary) / optional thin MCP adapter / existing bridge
         |
Versioned Operation API -> validation / transaction / revision
         |
Geometry Object Store <-> Shape Definitions + Instance References
         |
Geometry Evaluator
    + Direct Mesh / Parametric / Profile / Sweep / Loft
    + Implicit Field / SDF -> surface extraction
    + Explicit Mesh / Local Topology Editing
    + Heightfield / Landscape Adapter
         |
UE Editor Subsystem -> Dynamic Mesh / Static Mesh / Actor / Landscape
         |
World Query / Geometry Diagnostics / Collision / Persistence
```

实现优先复用 UE 原生能力及现有 ALCT 模块。Editor 执行层只接收白名单操作，不内置 LLM，不允许任意 Python/C++/shell 执行作为建模协议。CLI 优先；若已有可靠 MCP/HTTP/本地 Bridge，可复用而不必重复建设。MCP 仅包装同一协议，不能另写一套执行逻辑。涉及 UObject、资产、编辑器事务的提交须遵守 UE 线程约束；独立几何数据可在后台计算，主线程提交前校验 revision。

## 4. 数据模型：几何定义是源数据

采用版本化 JSON/USTRUCT 或与现有代码兼容的等价结构。正式 schema 必须可机器校验；以下结构及操作名为目标示例，不表示当前 CLI 已支持。持久 ID 与短 alias 分离，UE 坐标系、厘米、角度度数；明确局部/世界空间、pivot、轴、单位和默认值，不能依赖未记录的上下文。

| 类型 | 最小责任 |
|---|---|
| ShapeDefinition | 稳定 ID、schema_version、generator_version、根节点、节点 ID、参数、输入依赖、局部变换、精度/预算、source hash |
| ShapeNode | 生成/编辑操作及可寻址参数，支持输入节点引用；检查循环、非法输入、非有限值 |
| GeometryObject | 对象 UUID、definition ref、transform、pivot、材质/碰撞设置、ownership、UE 对象映射、revision |
| Assembly | 可选分组与父子引用，不隐式布尔、不强制合并 Mesh |
| TerrainDefinition | Landscape 引用、ALCT 自有编辑层、受影响范围、可重放操作及源版本 |
| WorldObject | 外部或 ALCT 对象的类型、bounds、transform、资产引用、加载状态、可写权限 |
| OperationBatch / Result | 操作顺序、request ID、expected revision、变更对象、错误及统计 |

例：一个弯曲的管道白盒；仅用于说明数据表达：

```json
{
  "schema_version": "2.0",
  "id": "pipe_def",
  "root": "sweep",
  "nodes": [
    {"id":"profile","op":"circle_profile","radius_cm":40},
    {"id":"sweep","op":"sweep","profile":"profile",
     "path_cm":[[0,0,0],[200,0,0],[300,100,100],[300,100,250]],
     "frame":"parallel_transport","caps":true}
  ]
}
```

调用方修改 profile.radius_cm 或 sweep.path_cm 中一项，Evaluator 重新计算必要几何；无需输出全部顶点。生成参数必须定义真实语义（例如半径与直径、长度是否含端盖）。源数据可单独保存或由可编辑数据资产/组件承载，且在保存、复制和重启后保持对应关系。缓存可重建；生成器版本变化必须可检测。

数学表达式并不是要求每个顶点存一条公式。优先支持形状生成函数和参数化控制；必要时通过有界表达式 AST 定义坐标/距离/高度函数，例如 z=f(x,y)。只允许有限的数学函数、变量及运算，验证数值域与采样预算，禁止执行任意用户代码。显式顶点和面是合法兜底，不能将任何网格强制反推为参数化函数。

## 5. Geometry Kernel

所有操作有统一的输入验证、坐标约定、精度和错误报告。后端选择依据明确几何操作与能力，不根据物件类别或玩法语义猜测。优先精确直接生成，再按调用意图使用隐式场；切换后端须显式记录可能的精度损失。

### 5.1 Direct / Parametric
- 基础形体：box、sphere、ellipsoid、cylinder、cone、capsule、torus、wedge/ramp、rounded_box。球与圆环不需要体素化。
- 自定义二维 profile（支持凹多边形，孔洞按能力声明）、extrude、revolve、sweep、loft；支持闭合/开放、截面方向、法向、端盖和分段精度。明确自交、截面对应、路径退化、扭转等限制。
- transform、mirror、repeat/array、taper、bend、twist、bulge、stretch；按轴/范围/遮罩或控制点进行局部形变。形变质量和边界约定必须有测试。
- Mesh Boolean union/subtract/intersect；倒角、shell、面挤出、局部切割按阶段实现。对锐边、精确尺寸、孔洞优先 direct geometry；不将所有形状重采样为体素。

### 5.2 Implicit Field / SDF
- 支持解析 primitive SDF、transform、union/subtract/intersect、smooth union；后续扩展 smooth subtract、局部噪声、warp、shell 等。有符号场以负值为内部、零等值面为表面；非均匀变换、平滑运算后不保证为精确欧氏距离，明确限制。
- 保存紧凑的场函数图，不让 AI 逐体素读写。按独立对象局部 AABB、误差/采样间距、最大样本数、最大内存和三角形预算提取 Mesh（候选 Marching Cubes）。对薄壁、狭孔、边界、拓扑变化和分辨率不足报告问题；不能静默丢失结构。
- 默认低成本预览、按需精度提高；后续视基准结果添加分块缓存和局部重建，非首版前置。
- 不用 SDF 替代所有锐边形体或 Landscape；不为整张地图建立密集三维体素网格。

### 5.3 自由拓扑与局部编辑
- 支持显式 polyhedron/mesh（顶点、边/面拓扑、法向等必要数据），以及按需区域化查询。正常参数编辑不需要读取 Mesh 全量。
- 支持选择逻辑面、边、顶点组、控制点或几何区域；逐步实现移动、挤出、倒角、局部切割、删除/补面等。选择器可用稳定节点/逻辑面 ID、局部空间范围、法向条件或带 revision 的拓扑 ID。
- 重建或布尔可能使底层 topology ID 失效；必须拒绝 stale selection 或显式返回映射/失效提示，不能猜测旧面编号。
- 若参数化图无法表达自由编辑，允许显式 fork/convert 为 mesh definition 或保存拓扑操作日志；告知后续参数关联与编辑限制，保留原始定义直到用户/调用方主动丢弃。
- 验证自交、退化三角形、非流形边、开放边界及法向。允许明确请求开放表面，不把所有开放网格当错误；实体布尔/碰撞则要求满足相应前置条件。

### 5.4 生成结果
默认优先可迭代的 Dynamic Mesh 路径（或现有已验证的可编辑 Static Mesh 路径），源数据与渲染后端解耦。显式 bake 可产生可复用 Static Mesh，保留来源、哈希、引用和重建能力。若沿用既有自动烘焙链路，证明增量修改不依赖图片或重新建整个物件。
区分 transform-only、vertex-only、topology、field、collision、navigation dirty；批次延迟碰撞更新。碰撞模式可显式指定；复杂静态通道不能被粗凸包误封。物理模拟、complex-as-simple 与导航限制按 UE 版本验证；失败如实返回。

## 6. 对象管理：支持拆件而不决定拆件

- create、delete、move、rotate、scale、copy、instance、group/ungroup、attach/detach、merge/bake、split（按明确选择器或连通分量）由调用方明确指定。
- 一份 ShapeDefinition 可供多个独立 GeometryObject 引用。相同 definition/生成设置通过 hash 共享缓存；位置不参与几何 hash。缓存复用与渲染实例化是不同概念，不要求每个实例都独立复制 Mesh。
- 共享原型修改须明确 scope=definition；默认单实例修改采用 copy-on-write 或等价隔离机制，保持对象 ID。组合多个对象不隐式吞并原对象；破坏性布尔必须显式授权，默认保留可编辑定义。
- 每个对象有独立身份、变换和引用关系；支持按 group、bounds、ID 查询和局部操作。重复对象可烘焙为共享 Static Mesh 或实例组件，但必须保留逻辑实例 ID 及可定位能力。
- 不内置物件类别模板；不要求 AssemblyPlan 或 LevelPlan 才能创建单个几何体。参考图理解、拆件策略、资产选型属于调用方。

## 7. Terrain / Heightfield

地形编辑与几何对象共享统一操作协议，但后端独立：Landscape 为 z=f(x,y) 的高度场，不是任意 3D 体积。悬挑和同 XY 多层结构用独立 Mesh/SDF；洞口按目标版本支持的 visibility 操作处理，无法安全处理时明确拒绝。
- create/import 高度场、raise/lower、flatten、smooth、noise、stamp、mask、沿显式 spline/路径 grade。参数包含区域、坐标、目标高度/强度、falloff、seed、采样精度与 blend 规则；支持 sample(height/normal/slope)。
- 可读取现有地形并对 ALCT 自有编辑层做局部可重放修改；人工层保持源数据，验证图层顺序、特殊 spline 层、最终合成结果及人工资产地基影响。不自动转换未启用编辑层的地形。
- 允许调用者提供确定的道路样条、平整区域和高差；不要求内置道路选址、坡度路径搜索、森林生成器、营地规则或其它关卡逻辑。
- 只更新明确影响区域，控制采样和编辑器刷新的开销；保存重载后仍能查询并修改源参数。大型 heightmap 可存为资产/文件引用，不默认传输给 AI。

## 8. World Query 与外部内容保护

- 默认返回短摘要：稳定 ID、类型、transform、AABB/必要时 OBB、资产路径、group、ownership、revision、loading status。支持区域过滤、分页、按需 detail、delta、对象形状查询。
- 按需查询 surface/normal、raycast、overlap、clearance、地形 sample、选区或正交截图。不要仅凭 AABB 判断镂空物体是否填满；准确度由碰撞体或几何查询决定，并报告数据来源/限制。
- 人工创建的 Actor、外部资产、未知归属内容、人工地形层默认只读；允许引用或显式放置其新实例。禁止擅自改动、覆盖、删除、移动外部对象。例外需明确对象、操作、范围、revision 与授权。
- 监听新增/删除/移动/属性修改、Undo/Redo、地图切换等变化，更新 world revision；支持 delta，避免反复全量扫描。
- World Partition 未加载区域标为 unknown；必要时先获得可靠 descriptor 或经授权加载。未知不是空白，不执行无法确认安全的写入。
- 人工编辑生成 Mesh 导致指纹变化时报告冲突，不反推原始函数、不自动覆盖。地形编辑同样检查对人工内容的间接影响。

## 9. AI 操作接口

优先沿用既有 CLI/Bridge，在同一版本化协议上提供少量入口。建议核心入口为 capabilities、query、execute、history（create/edit/combine 可作为 execute 子操作或 CLI 快捷命令）。不必为了满足命名而重写可工作的接口；不把每种 primitive 暴露成独立 MCP tool。

- capabilities：简短枚举可用操作及版本/限制；详细 schema 按 operation 或模块请求。
- query：按对象/区域/字段/精度查询，默认摘要，支持 pagination/delta。
- execute：结构化白名单批次，支持 create/edit/combine/terrain、preview/dry-run、commit、expected revision；支持局部 ID 引用、数组和批量变换。
- history：事务状态、undo/redo、变更记录；长任务可返回 job ID 和状态。
- JSON 是优先机器协议；紧凑 DSL 可后续实现为同一 AST 的语法糖，不新造第二套几何内核。禁止无约束自然语言直接触发底层写入。

以下为建议契约，不是现有命令：
```json
{
  "schema_version":"2.0",
  "request_id":"demo-001",
  "expected_revision":7,
  "ops":[
    {"op":"shape.define","id":"ring","shape":{"type":"torus","major_radius_cm":200,"minor_radius_cm":40}},
    {"op":"object.create","id":"ring_a","definition":"ring","at_cm":[0,0,100]},
    {"op":"object.instance","id":"ring_b","source":"ring_a","at_cm":[600,0,100]},
    {"op":"shape.patch","target":"ring_b","scope":"instance","set":{"minor_radius_cm":55}}
  ]
}
```
输出默认仅包含 ok、request_id、revision、changed IDs/counts、warnings、errors、timings_ms。示例中的字段命名须通过实际 schema 固化。错误包括 code、op_index、object_id、原因及修复建议。未实现返回 UNSUPPORTED_CAPABILITY；过期状态返回 STALE_STATE；相同 request_id 不同内容拒绝，重复请求不重复创建对象。stdout 单一 JSON，日志 stderr。
完整预检、生成临时数据、提交前复核保护及 revision；失败回滚可回滚操作。跨 UObject/资产文件不可假定完全原子，需检查点和部分失败报告。预览不写入世界或持久资产。CLI/MCP 默认本地限制并防止任意代码执行。Skill 只提供最短操作手册、查询与验证方法，不嵌入关卡设计方法。

## 10. 性能与敏捷性

测量真实端到端耗时，不只测数学函数。分别统计请求解析、几何生成、UE 提交、碰撞、烘焙、保存/重载、查询、调用次数、失败重试、上下文及峰值内存；截图与视觉模型不是正常编辑必需路径。
- 默认以短 ID、参数 patch、数组实例、批量事务、按需 schema、分页和 revision/delta 控制数据规模。
- 不为单个参数改动重建其他对象，不因移动对象重算顶点，不按每条命令强制烘焙或重载地图；避免每次返回整个 world 或 topology。
- 参数/节点 hash 和 dirty propagation；明确精度、采样、节点深度、资源预算及取消机制。复杂运算允许长任务，但不能阻塞无关短命令。
- 初始可检验目标（待目标硬件/版本基准确认，不是已达成指标）：局部摘要 ≤ 2,000 tokens；创建/查询/修改一件普通几何通常 1–3 次调用；简单 transform/参数修改 p95 ≤ 1 秒（排除首次启动和显式保存）；100 个简单对象的批量创建 p95 ≤ 30 秒；复杂 SDF 以采样预算和阶段耗时报告。记录实际 tokenizer、模型、冷/热缓存、UE 版本、三角形数及碰撞设置。不满足时记录瓶颈和修订目标，不牺牲数据正确性或外部资产保护。

## 11. 分阶段开发与验收

| 阶段 | 交付与通过条件 |
|---|---|
| 0 现状审计 | 现有接口与能力清单、目标版本探针、回归基线、迁移计划；无需重写可工作的模块 |
| 1 几何闭环 | 创建 box/sphere/torus 与自定义 profile；可查询源定义、patch 参数、独立对象、变换、碰撞、事务、保存重载；不依赖截图 |
| 2 形状自由度 | sweep/loft、布尔、基础形变、SDF primitive/组合及表面提取；通过薄壁/孔洞/精度与错误测试；显式 mesh 和基本局部顶点/面编辑 |
| 3 对象和世界 | 复用/实例隔离、分组、显式分离、外部 Actor 感知与保护、增量查询、共享修改与局部重建 |
| 4 地形 | 独立 Landscape 层、局部 heightfield 生成及编辑、采样、显式路径 grade、与独立异形 Mesh 组合、保存重载和外部保护 |
| 5 工程化 | 补齐局部拓扑操作、缓存、预算、错误恢复与端到端性能基准；视实际需求增加 DSL/MCP/烘焙优化 |

各阶段尽量复用已有代码，按依赖调整顺序；每阶段交付源码、schema、最小示例、测试、运行说明、能力列表和已知限制。未完成的功能禁止用空实现冒充成功。

### 通用测试矩阵（不依赖特定物体类别）

| 用例 | 验证 |
|---|---|
| Sphere + torus | 真三维曲面、不同视角尺寸一致、圆环孔洞保留 |
| 凹轮廓平台 + 开孔墙 | profile/boolean、锐边、碰撞、局部改尺寸 |
| 弯曲空心管道 | sweep/shell、改变路径与半径、洞口/内部净空 |
| 不规则岩石/洞穴白盒 | SDF 融合、相减、形变、预算、碰撞 |
| 异形屋顶 | loft、多截面及控制点编辑 |
| 局部网格编辑 | 按逻辑面/选区挤出、变更拓扑后旧选择失效检测 |
| 模块化工业设备外壳 | 多个独立外部视觉构件、显式分组、复用、局部修改；不考察领域知识 |
| 20 个重复立柱 | 共享原型、一根独立修改、全部修改、无关对象不重建 |
| 山地平台 | Landscape raise/flatten/noise、指定路径 grade、局部重放 |
| 地形与悬空岩体 | Landscape 与 SDF 共存、外部对象保留 |

每个适用用例都需测试 create→query→patch→undo/redo→save→reload→patch；以尺寸、截面、包围盒、孔洞、连通性、碰撞、对象 ID、源数据指纹、局部变更范围和性能等数据判定。正交截图可辅助人工复核，但单视图轮廓相似度不是通过标准。参考照片重建的成功不证明几何编辑能力完备，失败也不能单独定位几何内核故障。

### 回归、负向测试与完成定义
- 非有限数、重复 ID、环依赖、非法范围、自交、超预算、缺失引用、失效拓扑选择、旧 revision、部分失败、重复请求、取消、手工资产冲突、未加载区域。
- 证明确实修改了形状源数据；无全图重建、无隐式合并或外部覆盖；保存重载后无需原始截图或历史聊天即可继续编辑。
- 提供实际自动化测试报告和 UE 验证证据；没有 UE 环境时明确区分纯数据层测试与尚未执行的编辑器测试。

## 12. 兼容与范围控制

保留项目名 ALCT，不要求另起仓库。旧 LevelPlan、森林示例、道路下界/solver、图片生成链路或其它现有扩展仅在确实存在时按兼容性评估处理；不得将其当作核心必经依赖。旧 plan schema 与新的几何 schema 明确区分，提供迁移或独立适配，禁止静默重解释旧数据。README 和 capability 输出反映实际实现，不将本文目标描述为已完成。

暂不建设自动设计框架、类别先验库、通用图像转网格系统、复杂人工建模 UI、全局体素世界、实时运行时生成、完整 PCG、多人协作和跨版本兼容层。优先做好一件事：让 AI 像操作 BSP 一样通过简洁数据指令快速创建和编辑形状，同时具备远超传统 BSP 的造型自由度。
