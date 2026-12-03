# ALCT — AI-native Geometry Editing Kernel for UE5

ALCT 的目标是成为 AI 可直接调用的 UE5 白盒几何编辑工具（可理解为具备自由造型能力的 AI 版 BSP），通过持久化的参数、函数、控制点及拓扑数据创建和编辑结构、物件与地形。Mesh 是几何定义的计算结果；关卡规划、参考图理解和语义拆件由上层 Agent/Skill 决定，不是 ALCT 核心职责。

**新版开发规格（Codex 接手入口）：[docs/spec.md](docs/spec.md)**。文档区分目标能力与已实现功能，要求先审计现有代码，再增量开发，不盲目重写。

## 当前仓库已记录的原型

原 README 记录了 UE 无关的早期 Python 原型：计划基本校验、道路坡度理论下界及简单依赖影响提示。影响提示不完整，不能用于执行更新；理论下界不证明路线可行。这些属于旧版规划方向的兼容功能，不再是新版几何内核的必经路径。实际工作区的 UE 插件、桥接及实验能力须由 Codex 审计验证，不能从目标规格推断已实现。

原型需要 Python 3.9+，无第三方依赖。在本目录运行：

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
