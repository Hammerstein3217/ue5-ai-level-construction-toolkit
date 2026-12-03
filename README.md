# ALCT — AI-native Geometry Editing Kernel for UE5

ALCT 的目标是成为 AI 可直接调用的 UE5 白盒几何编辑工具（可理解为具备自由造型能力的 AI 版 BSP），通过持久化的参数、函数、控制点及拓扑数据创建和编辑结构、物件与地形。Mesh 是几何定义的计算结果；关卡规划、参考图理解和语义拆件由上层 Agent/Skill 决定，不是 ALCT 核心职责。

**新版开发规格（Codex 接手入口）：[docs/spec.md](docs/spec.md)**。文档区分目标能力与已实现功能，要求先审计现有代码，再增量开发，不盲目重写。

## 当前可用入口

在 AGLS 工程中用 `python -m alct geometry` 编辑几何文档。所有文档的生成对象集中到项目内的 `ALCT_Objects` 关卡，按文档分组。输入是带版本的 JSON 批次，覆盖参数形体、凹轮廓与孔洞、放样、空心扫掠、SDF 组合、局部形变、显式网格编辑和 Landscape 高度场。源定义和对象可查询，并可通过源数据修订撤销、重做和续改。

v0.4.0 提供 Windows / UE 5.8.4 的原生 Editor 插件和 AI 可调用的 Python 命令行。完整包可以直接运行命令行，也可以把其中的 `ue/ALCTEditor` 目录复制到工程的 `Plugins/ALCTEditor`。单独安装原生插件可下载独立插件包。[GitHub Releases](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases)

| 入口 | 用途 |
|---|---|
| [几何操作手册](docs/geometry-workflow.md) | 环境配置、最小示例、坐标与提交约定 |
| [AI 调用指南](docs/ai-integration.md) | JSON 输入输出、命令调用和重试约定 |
| [操作批次 schema](schema/geometry-2.0.json) | 输入格式和白名单 |
| [能力审计与测试矩阵](docs/kernel-audit.md) | 已实现、待完善、扩展和真实 UE 验收证据 |
| `python -m alct capabilities` | 查询操作、形状和后端能力 |

## 兼容入口

旧 `validate`、`road-bounds` 和 `diff` 保留早期 LevelPlan 能力。`blockout` 保留 AGLS 白盒描述和只读场景检视。`photo-prop`、森林、营地和道路规则作为上层扩展，与几何操作协议独立。

Python 验证器无需第三方依赖，已用 UE 自带的 Python 3.11 验证。在仓库根目录运行以下命令。

```sh
python3 -m alct capabilities
python3 -m alct validate examples/forest.json
python3 -m alct road-bounds examples/forest.json
python3 -m unittest discover -s tests -v
```

## 新版开发优先级

1. 审计现有实现、测试和目标 UE 版本，验证桥接、几何及保存重载能力。
2. 打通数据化几何创建、查询、局部编辑、碰撞及持久化闭环。
3. 扩展曲面、截面、扫掠、放样、SDF、形变和自由拓扑编辑。
4. 完善独立对象、共享原型、空间查询、人工资产保护与局部地形编辑。
5. 基于真实端到端测试优化响应时间、工具调用次数和上下文大小。

不要在现有地图上试验未经验证的写入。CLI/Bridge 优先复用，MCP 和紧凑 DSL 可按需作为同一协议的适配层。
