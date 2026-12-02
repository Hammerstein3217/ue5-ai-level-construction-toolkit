# ALCT 初始核心

UE 无关的早期原型，不会修改 UE 工程。完整目标及保护要求见 `docs/spec.md`。目前提供计划基本校验、道路坡度理论下界及简单依赖影响提示。尚未实现路径求解、完整 schema、地形、Actor 感知、插件、持久计划管理或 apply。影响提示不完整，不能用于执行更新；理论下界不证明路线可行。

需要 Python 3.9+，无第三方依赖。在本目录运行：

```sh
python3 -m alct capabilities
python3 -m alct validate examples/forest.json
python3 -m alct road-bounds examples/forest.json
python3 -m unittest discover -s tests -v
```

接手时先获取目标 UE 版本、操作系统及测试工程，按规格 Phase 0 验证 API，再补全 schema 和无 UE 核心。建立 UE 插件与桥接前必须落实外部资产默认保护；不要在现有地图上试验未经验证的写入。
