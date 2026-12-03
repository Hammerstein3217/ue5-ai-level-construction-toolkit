# 用 ALCT 搭建 AGLS 白盒

1. 用 `python -m alct capabilities` 确认当前施工能力。涉及已有地图时先用 `blockout inspect <地图包名>` 查询已加载的 Actor、包围盒和保护状态。`--bounds-cm` 可传最小 X Y Z 和最大 X Y Z。按 `next_offset` 分页，并对未知或未加载区域保留判断。
2. 根据需求整理空间拓扑、标高、通行净空和拆件。保留人工资产。优先复用现有 Static Mesh，规则构件用参数化形体，独特部分拆成可独立修改的 Actor。选形和拆件依照需求决定。
3. 把构件写入计划。改位置和方向时保留同一个对象 UUID。删除对象等于在下一版计划省略对应 UUID。复杂体形用有限个独立构件表达，确认形状规格是否足够。
4. 运行 `blockout validate` 和 `blockout preview`。逐项确认施工范围，然后携带同一个计划和 `preview_token` 执行 `blockout apply`。下一次改动从上版计划开始，并递增修订号。
5. 报告 `apply` 的重载结果。必要时单独执行 `blockout verify` 或 `inspect`。实际跑图、胶囊净空、AI 导航和游玩节奏需要额外检查。

## 形状与锚点

坐标、长度使用 UE 厘米，`yaw_deg`、`pitch_deg` 和 `roll_deg` 使用 UE Rotator 的角度约定。旋转发生在对象锚点，面向局部 +X。缩放通过形状尺寸完成。

| `kind` | 参数 | 锚点 |
|---|---|---|
| `box` | `size_cm` 为 X、Y、Z 三个方向的完整长度 | 体积中心 |
| `stairs` | `size_cm` 为总深、总宽、总高，另有 `steps` | 底面中央，第一级从 -X 起 |
| `sphere` | `radius_cm` | 球心 |
| `torus` | `major_radius_cm` 为中心线半径，`minor_radius_cm` 为管半径 | 环心，圆环位于 XY 平面 |
| `extrusion` | `outline_cm` 为 3–192 点的简单凹／凸局部 XY 轮廓，`height_cm` 沿局部 +Z，最小 0.05 cm。可提供 `holes_cm` 作为至多 24 个通孔轮廓 | 轮廓坐标原点，底面 Z 为 0。用三轴旋转把剖面定向到竖直面或斜面 |
| `profile_loft` | `sections` 为 2–16 层 `{z_cm, outline_cm}`。从 Z=0 开始递增，各轮廓点数、绕序与对应点顺序一致。通过增加收边截面控制倒角和圆角 | 首层轮廓坐标原点 |
| `asset` | `path` 为现有 Static Mesh 包路径 | 资产自身枢轴，原始尺寸 |
| `anchor` | 无几何，可作为组合根或子组件定位点 | Actor 位置 |

通过 `parent_id` 引用计划内的另一个构件 UUID。子件的 `location_cm` 和角度是父件局部值。可嵌套，循环引用会在施工前报错。在 World Outliner 中选中组合根移动整件，展开后可按支组选取。网格对象可通过 `material_path` 指定第一个材质槽使用的现有材质。

`extrusion` 和 `profile_loft` 均可声明 `recesses`。每项使用 `{outline_cm, depth_cm, side}`，`side` 为 `start` 或 `end`。通孔与浅凹槽合计至多 24 个，各轮廓需完全位于截面内部并彼此分离。施工后会检查封闭网格、通孔和凹槽深度，并从反面确认凹槽背板仍可碰撞。重载时复核父子关系和相对变换。

[白盒案例](../examples/blockout_lab.json) 演示了旧计划格式。[几何操作手册](geometry-workflow.md) 介绍新版操作批次、参数更新及源数据查询。

## 施工边界

- 施工包固定在 `/Game/Levels/Testing/ALCT/` 的非 World Partition 新关卡内。包指纹和计划哈希用于识别变更，默认玩家由 `ALS_GameMode_SP` 显式指定。
- 人工 Actor 可通过 `inspect` 查询。上版 ALCT 关卡若出现任何外部保存，继续施工会返回 `EXTERNAL_EDIT`。这个版本的保护粒度为整个地图包。World Partition 已加载 Actor 可以查询，未加载描述符的完整枚举仍待实现。
- 生成几何使用 Static 级别的三角网格碰撞，圆环会对实体与中央孔洞各打一条射线。现有 Static Mesh 沿用资产自身的碰撞几何。可游玩性需通过 PIE 验证。
- 本地 Windows commandlet 每个作业启动一次编辑器。成功保存后再启动独立进程重载。旧计划可用旧修订回退。[森林白盒流程](forest-workflow.md) 提供原生地形施工与受坡度限制的道路求解。新版几何入口提供 SDF 与修订撤销重做。
