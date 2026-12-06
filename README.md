# ALCT for Unreal Engine 5

**AI Level Construction Toolkit** 用可编辑数据制作 Unreal Engine 5 关卡白盒和多边形几何。你可以从一份关卡需求生成布局、审查动线、预览并构建 UE Level，也可以直接用 JSON 创建、组合和修改单件几何。构建后的草案、对象 ID 和修订记录可继续用于编辑。

| 工具 | 能做什么 |
| --- | --- |
| **Paper Layout 工作台** | 从文字、参考图、PDF 或布局 JSON 开始，检视固定 45° 白盒、区域、路线、尺寸、组件和估时。按项目角色尺寸审查净空、坡度、承托与通行连接。 |
| **城市街区规划** | 在城市街区配置下，先审查道路层级、建筑入口、地块、步行和车行动线，再按可追溯的规划记录生成或修改布局。可在构建时按主路、支路等分组合并静态几何，草案仍可按源构件编辑。 |
| **Geometry 2.0** | 通过批次操作创建参数形体、拉伸、放样和显式网格。支持定义与实例复用、局部变换、形状与拓扑编辑、组合、查询、版本记录和撤销重做。 |
| **Landscape** | 导入 16 位 R16 高度图，或从已保存的 UE Level 读取 ALCT 托管地形。生成层与手工雕刻层分别保存，可还原到另一关卡。 |
| **UE 构建和校验** | 在构建前展示目标和改动范围。保存关卡后独立重载并核对 Actor 与构建记录。 |

AI 从当前输入判断物体结构与拆分粒度，并记录部位与 Geometry ID 的对应关系。Geometry 2.0 执行可查询的通用几何操作。场景指导由 Paper Layout 的通用关卡、室内关卡或城市街区配置提供。现有构件库可由用户显式选用。

## 开始使用

从 [v0.7.0 发布页](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.7.0) 下载源码与规则包，或克隆默认分支。地形扩展沿用 [v0.6.0 的 ALCTEditor 插件](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.6.0)，其 Win64 二进制对应 UE 5.8.4。

已验证的环境为 Windows、Python 3.11 和 UE 5.8.4。一般白盒构建使用 UE 的 Python Script Plugin 与 Geometry Scripting，原生地形读写还需要与引擎构建匹配的 ALCTEditor 插件。AI 生成、修改和审查需要已登录的 Codex CLI。PDF 参考输入需要 `pdftoppm`。打开示例、导入布局 JSON、纸面测量和确认构建可在本地使用。

在仓库根目录运行以下命令，把 UE 安装目录和工程路径换成你的实际位置。随后打开 [Paper Layout 工作台](http://127.0.0.1:8765/)。

```powershell
$UE = 'C:/Program Files/Epic Games/UE_5.8'
$Project = 'D:/Projects/MyProject/MyProject.uproject'
$Python = "$UE/Engine/Binaries/ThirdParty/Python3/Win64/python.exe"
$Editor = "$UE/Engine/Binaries/Win64/UnrealEditor-Cmd.exe"

& $Python -m alct_layout --project $Project --editor $Editor --port 8765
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
| 随机出生、撤离和点位读回 | [UE 编辑器示例源码](examples/raid_workflow/README.md) |
| 查看可运行输入 | [水闸检修站布局](examples/paper_layout.json) · [Geometry 批次](examples/geometry_batch.json) |
| 理解架构与验证覆盖 | [架构与职责](docs/ALCT-Architecture-Refactor.md) · [任务配置](docs/ALCT-Task-Profile-Spec.md) · [内核能力与验证矩阵](docs/kernel-audit.md) |

工作台监听本机回环地址。启动 AI 流程时，所提供的需求和参考会交给已配置的 Codex CLI 处理。关卡和施工数据保存在本地 UE 工程。
