# 可编辑出生点与撤离点

本目录提供 UE5 编辑器示例源码。关卡设计者提供自己的房间、出生位和撤离设施。运行时使用 Player 0 的 Pawn，固定、随机和条件撤离共享一套进入、离开、倒计时和关卡重载逻辑。示例以单机 PIE 为验收范围。

## 生成蓝图

1. 将 `WSEdit` 复制到目标工程的 `Plugins` 下，使用匹配的 UE C++ 工具链编译并启用它，同时启用 Python Script Plugin。
2. 生成节点描述。示例命令使用引擎自带的 GameModeBase；有自定义角色和控制器的项目可将父类换成自己的 GameMode。
3. 在 UE 控制台运行 `WS.Author "D:/Work/raid-graphs.json"`。成功后生成两个界面蓝图、一个 GameMode、一个撤离触发器以及同名的 `.ok` 回执。生成命令会检查目标资产是否存在。再次生成时请使用新的资产目录。
4. 在 UE 控制台运行 `py "D:/Work/raid_workflow/create_variants.py" --asset-root /Game/RaidDemo`，生成随机开放和条件开放的撤离子类。

```powershell
python write_graph_spec.py D:/Work/raid-graphs.json --asset-root /Game/RaidDemo --parent-mode /Script/Engine.GameModeBase
```

生成的 GameMode 从带 `Wangshu.RaidStart` 标签的 PlayerStart 中选择出生点。随机撤离按局抽取，条件撤离通过 `UnlockExit` 事件开放。玩家进入已开放设施后开始三秒登乘倒计时，提前离开会取消。成功后显示撤离提示，再次载入当前关卡。角色与控制器由所选父 GameMode 提供。

## Paperlayout 与 UE 之间的点位

`paper_points.py` 从当前编辑器世界读取原生 Actor 的世界位置和朝向，将其写入草案副本中的 `socket` 结构。已有房间和设备几何保留在原位置。标签中的 `<id>` 是项目自行分配的稳定 ID。

| Actor 标签 | 所属区域 | 写回内容 |
| --- | --- | --- |
| `Wangshu.RaidStart.<id>` | `<id>` | `spawn_<id>`，局部 X 轴表示出生朝向 |
| `Wangshu.Exit.<id>` | `evac_<id>` | `exit_<id>`，触发中心、开启类型和局部盒尺寸说明 |
| `Wangshu.BayLight.<id>`、`Wangshu.WorkLight.<id>` | 与撤离设施相同 | 隶属于设施的局部灯位、强度和半径说明 |

```text
py "D:/Work/raid_workflow/paper_points.py" "D:/Work/input.json" "D:/Work/output.json"
```

在工作台中打开输出文件，核对点位后保存草案。UE 自身的 GameMode 和触发行为由项目蓝图执行。对已由该草案构建的关卡，可运行下面的脚本设置 GameMode、创建或移动出生点及撤离触发器。重复运行会按标签复用已有实例。场景灯具可按写回的灯位和项目灯光资产单独布置。

```text
py "D:/Work/raid_workflow/apply_points.py" "D:/Work/output.json" --asset-root /Game/RaidDemo --trigger-half-size 56 60 90
```

盒半尺寸按 X、Y、Z 输入，单位为厘米。本命令在编辑器事务中修改当前关卡，默认由设计者检查后保存，也可显式加 `--save`。将同一标签改为另一种开启类型时，先在编辑器中调整该实例的蓝图类。

## 选择候选出生位置

可选的 `select_spawn.py` 使用 Shapely 2.x。在仓库中运行 `python examples/raid_workflow/select_spawn.py layout.json seeds.json candidates.json`。输入种子是含 `id`（区域 ID）和 `pos`（XYZ 厘米）的列表。脚本在种子附近的连通地面采样，按眼高遮挡和可起步方向输出候选坐标与朝向。内置阈值取自示例角色尺寸，材质路径中的 glass 用于初步识别透明隔断。最终点位需要结合项目材质和实际碰撞在 UE 中复测。

## 验证

`spawn_views.measure` 在角色视高采样水平方向，返回指定距离内无遮挡的方向数。将透明构件传入 `transparent`，使玻璃不计为视觉遮挡。`can_step_forward` 按项目角色的胶囊体检查起步空间。比较改动前后时使用同一高度、采样数和距离。在 PIE 中另行验证实际玩家得到控制、从宿主区域走入设施、锁定状态、离开取消和成功撤离。
