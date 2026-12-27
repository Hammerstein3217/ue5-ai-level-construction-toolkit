# ALCT for Unreal Engine 5

**AI Level Construction Toolkit** 用可编辑数据制作 Unreal Engine 5 关卡白盒和多边形几何。你可以从一份关卡需求生成布局、审查动线、预览并构建 UE Level，也可以直接用 JSON 创建、组合和修改单件几何。构建后的草案、对象 ID 和修订记录可继续用于编辑。

| 工具 | 能做什么 |
| --- | --- |
| **Paper Layout 工作台** | 从文字、参考图、PDF 或布局 JSON 开始，在透视视口检查白盒、区域、路线、尺寸和组件，并按工程角色尺度审查净空、坡度和通行连接。 |
| **城市街区规划** | 在城市街区配置下，先审查道路层级、建筑入口、地块、步行和车行动线，再按可追溯的规划记录生成或修改布局。可在构建时按主路、支路等分组合并静态几何，草案仍可按源构件编辑。 |
| **Geometry 2.0** | 通过批次操作创建参数形体、拉伸、放样和显式网格。支持定义与实例复用、局部变换、形状与拓扑编辑、组合、查询、版本记录和撤销重做。 |
| **[ALCT Live](ue/ALCTLive/README.md)** | 在已打开的 UE 项目里用 CLI 查询 Actor、独立截图、预检并分批摆放物件。可检查编辑冲突、按任务撤销，也可替换同路径网格。 |
| **[资产参考与误差反馈](docs/reference-workflow.md)** | 按具体对象和局部通用结构两路补查资料，提取图像特征，冻结建模决策，自动对照正交或透视参考并标出失败部位。 |
| **[PBR 游戏资产](docs/game-assets.md)** | 将单个形状、Geometry 批次或指定修订发布为 UE 静态网格，支持倒角、加权法线、双 UV、材质实例、碰撞、Nanite、FBX 导出和独立 Windows Cook。 |
| **Landscape** | 导入 16 位 R16 高度图，或从已保存的 UE Level 读取 ALCT 托管地形。生成层与手工雕刻层分别保存，可还原到另一关卡。 |
| **UE 构建和校验** | 在构建前展示目标和改动范围。保存关卡后独立重载并核对 Actor 与构建记录。 |

AI 从当前输入判断物体结构与拆分粒度，并记录部位与 Geometry ID 的对应关系。Geometry 2.0 执行可查询的通用几何操作。场景指导由 Paper Layout 的通用关卡、室内关卡或城市街区配置提供。现有构件库可由用户显式选用。

用户要求高精度、精修或特写，或使用场景需要第一人称近看和展示时，`alct-agent` 自动选用 [Hero 档](docs/game-assets.md#高精度硬表面道具)。先按[建模规划与灰模验收](docs/asset-design.md)核对 UE 原始截面与轮廓，再由后台 Blender 5.x 逐件处理倒角、低模、UV 和烘焙。`Hero.blend` 保留高低模，UE 只发布低模和材质。白盒和指定普通档不调用 Blender。变截面扫掠、薄壁和曲面开槽见[构造示例](docs/surface-construction.md)。

## 开始使用

从 [v0.11.0 发布页](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.11.0) 下载源码与规则包，或克隆默认分支。参考图分析、Hero 精修和实体几何的变化见[中文更新日志](CHANGELOG.md)。地形扩展沿用 [v0.6.0 的 ALCTEditor 插件](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.6.0)，其 Win64 二进制对应 UE 5.8.4。

需要边编辑边协作时，另下载 `ALCTLive-v1.1-UE5.8.4-Win64.zip` 或编译源码包中的 `ue/ALCTLive`。按[安装说明](ue/ALCTLive/README.md)启用插件。普通布局构建和 PBR 资产发布不依赖 Live。

已验证的环境为 Windows、Python 3.11 和 UE 5.8.4。一般白盒构建使用 UE 的 Python Script Plugin 与 Geometry Scripting，原生地形读写还需要与引擎构建匹配的 ALCTEditor 插件。AI 生成、修改和审查需要已登录的 Codex CLI。PDF 参考输入需要 `pdftoppm`。打开示例、导入布局 JSON、纸面测量和确认构建可在本地使用。

在仓库根目录运行以下命令，把 UE 安装目录和工程路径换成你的实际位置。随后打开 [Paper Layout 工作台](http://127.0.0.1:8765/)。

```powershell
$UE = 'C:/Program Files/Epic Games/UE_5.8'
$Project = 'D:/Projects/MyProject/MyProject.uproject'
$Python = "$UE/Engine/Binaries/ThirdParty/Python3/Win64/python.exe"
$Editor = "$UE/Engine/Binaries/Win64/UnrealEditor-Cmd.exe"

& $Python -m alct_layout --project $Project --editor $Editor --port 8765
```

### 桌面启动与打开关卡

在 Windows 上执行一次以下命令，之后双击桌面的 **ALCT Paper Layout** 即可。安装器为此工程编译 **ALCTStudio.exe**，生成 CLI 入口，并配置 UE 和 Python 路径。应用使用系统 WebView2 Runtime 承载 WebGL 视口，自动启动或复用本地 ALCT 后端。默认端口为 8768。首次编译需要 .NET Framework 4.x 编译器和 WebView2 SDK，安装器会下载并校验所需 SDK。

```powershell
.\Install-WorkbenchShortcut.ps1 -Project $Project -Editor $Editor
```

选择 **打开 UE 关卡** 可以搜索当前工程 Content 中已保存的地图。选择构建记录可以恢复可编辑 Paper Layout，选择 **当前关卡 · Actor 快照** 可以通过 UE 读取磁盘版本，检查已加载 Actor 的类别、变换、边界及网格引用并导出 JSON。快照的范围限于已加载 Actor，不包含蓝图执行图。**导入 JSON** 可以重新打开布局或 Actor 快照。

在地图上点 **框选** 并拖动，松手会把布局 ID、源版本指纹、参考平面上的四角坐标、命中构件的 ID 和世界位置复制为纯文本，可直接粘贴到 CLI。空地也可框选。斜俯视会选中投影范围内前后重叠的构件，可用建筑、楼层筛选缩小范围。**复制定位** 可再次复制上次选区。

**按住右键** 原地转头，同时按 **W/S** 沿视线前进、后退，按 **A/D** 左右平移。松开右键停止飞行。**Alt + 中键拖动** 环绕，**中键拖动** 平移，**滚轮** 缩放，视口有焦点时按 **Z** 聚焦当前框选或所选构件。楼层平面使用正交投影。透视视角下，框选四角沿各自的射线投影到楼层参考面。选框横跨地平线时，定位文本标明采用穿过观察中心的视图平面。

从工程根目录运行以下命令，Codex 和其他 CLI 都可通过相同入口发布。应用正在显示的草案经现有保存 API 写入后也会自动刷新。窗口有未保存编辑时，可以先导出本地编辑，再点 **载入外部更新**。状态命令返回实际显示的草案、视口布局指纹和实例数。

```powershell
.\Saved\ALCT\Desktop\alct-cli.cmd publish .\edited-layout.json
.\Saved\ALCT\Desktop\alct-cli.cmd show <draft_id>
.\Saved\ALCT\Desktop\alct-cli.cmd status
```

### 从布局到 UE

1. 打开内置的**水闸检修站**，或提供文字、参考图和角色尺度以制作草案。也可导入已有的 Paper Layout JSON。
2. 检视区域、路线、实际几何和审查结果。街区项目选择 **城市街区**，可先生成带证据、修改建议和验证条件的规划记录。
3. 点击 **预览构建**，选择目标并核对预览。编辑现有 UE 关卡前，先保存关卡并切换出去。
4. 确认构建，等待 UE 独立重载校验。进入 UE 实测角色通行、镜头、NavMesh 或车辆转弯。Paper 分数和重载结果分别反映纸面测量和存盘校验。

| 构建目标 | 用法 |
| --- | --- |
| **新建 Level** | 将当前草案构建到一个未使用的包路径。 |
| **指定现有 Level** | 增量更新目标内的布局。当前布局的受支持 UE 手工修改可按[同步流程](docs/paper-layout.md#指定现有-level-时保留手工修改)保留。 |
| **覆盖已有 Level** | 用当前草案替换整个已由 Paper Layout 管理的目标关卡。输入目标路径、检查预览并单独确认。工具先备份原关卡与施工索引，纯 UE 手工改动保存在备份中。 |
| **共用 ALCT Level** | 在固定的共用工作关卡中管理 ALCT 几何。 |

指定、覆盖的目标使用不带 World Partition、子关卡或外部 Actor 包的单一 Level。保存 `Saved/ALCT` 中的草案、施工记录和校验数据，便于继续编辑。

### 用 AI 操作几何

在 Codex 中可使用仓库提供的 [alct-agent](skills/alct-agent/SKILL.md) 和 [alct-paper-layout](skills/alct-paper-layout/SKILL.md)。将各 Skill 目录完整复制到 Codex 可发现的 Skill 路径即可，保留其引用文件。独立物体从[结构规划记录](skills/alct-agent/references/structure-plan.md)和实际能力查询开始，关卡、动线和施工使用 Paper Layout。

```powershell
& $Python -m alct capabilities --geometry-only
& $Python -m unittest discover -s tests -q
```

## 文档与示例

| 我想了解 | 入口 |
| --- | --- |
| 安装、编辑、读回地形、构建或覆盖 | [Paper Layout 手册](docs/paper-layout.md) · [安装与本机接口](docs/paper-layout-ai-install.md) |
| 设计、城市动线、接缝和 UE 审查 | [Paper Layout 设计规则](docs/paper-design-rules.md) · [Open World City Planner](https://github.com/Hammerstein3217/open-world-city-planner) |
| 参数几何、批次操作和局部编辑 | [几何操作手册](docs/geometry-workflow.md) · [AI 调用指南](docs/ai-integration.md) · [Geometry 2.0 Schema](schema/geometry-2.0.json) |
| 发布可打包的静态道具 | [游戏资产手册](docs/game-assets.md) · [双材质管座示例](examples/pipe_socket.asset.json) · [资产配置 Schema](schema/game-asset-1.0.json) |
| 随机出生、撤离和点位读回 | [UE 编辑器示例源码](examples/raid_workflow/README.md) |
| 查看可运行输入 | [水闸检修站布局](examples/paper_layout.json) · [Geometry 批次](examples/geometry_batch.json) |
| 理解架构与验证覆盖 | [架构与职责](docs/ALCT-Architecture-Refactor.md) · [任务配置](docs/ALCT-Task-Profile-Spec.md) · [内核能力与验证矩阵](docs/kernel-audit.md) |

工作台监听本机回环地址。启动 AI 流程时，所提供的需求和参考会交给已配置的 Codex CLI 处理。关卡和施工数据保存在本地 UE 工程。
