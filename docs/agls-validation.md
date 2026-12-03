# AGLS 工程验证

验证环境为 Windows、AGLS v2.0.1、UE `5.8.4-58902052+++UE5+Release-5.8`。引擎自带 Python 3.11.8。原生探针使用 Visual Studio Build Tools 2022 与 Windows SDK 10.0.26100.0 构建。

| 项目 | 实测结果 |
|---|---|
| UE 接入 | 本地 Python commandlet 在目标 AGLS 工程中后台运行。原生 C++ Editor 插件可打包，并可通过命令行在同一工程显式加载。 |
| 几何与碰撞 | `blockout_lab_r001` 生成 15 个构件，其中 2 个引用同一个已有 Static Mesh。保存后独立重载校验了 Actor、变换、几何边界、封闭网格和查询碰撞配置。圆环实体射线命中，中央孔洞射线穿过。默认玩家为 `ALS_AnimMan_CharacterBP`。 |
| 增量与重试 | `blockout_lab_r002` 重建 1 个圆环、移动 1 个球体，另外 13 个构件跳过重建。旧版关卡 SHA-256 保持相同。重复施工校验并复用同一新版。 |
| 冲突与失败 | 错误预览令牌返回 `STALE_STATE`。找不到引用资产时返回 `INVALID_ASSET`，目标关卡未生成。单元测试覆盖外部修改导致的 `EXTERNAL_EDIT`。 |
| 读取现有地图 | 对 `HumanAI_ExampleScene01` 执行了范围查询与分页，识别出 69 个受保护的已加载 Actor，并返回可查询的 Static Mesh 资源引用。地图 SHA-256 在查询前后相同。 |
| Landscape 编辑层探针 | 在临时关卡创建 8×8 高度采样的 Landscape，向 `ALCT_Probe` 写入一个高度点并读回，原始层的同一采样保持原值。实际施工见下表。 |
| 撤销与回退 | 后台 commandlet 的原生 Undo 探针未恢复临时 Actor 修改。施工回退采用旧版关卡，失败批次在保存前丢弃临时世界。 |
| 试玩 | PIE、完整通行路线与 AI 导航待验证。 |

## 森林白盒

| 项目 | 实测结果 |
|---|---|
| 第一版 `forest_agls_r001` | 在当前 AGLS 中保存并重载了 604.8 米见方的原生 Landscape，含四乘四个组件、64,009 个高度采样和名为 `ALCT_Terrain` 的编辑层。独立读取比较源层与最终高程，91 个地形碰撞检查点的最大高度误差约 0.03 cm。两条 6 米宽的道路实测纵坡约 11.70%，低于各自的 12% 上限。 |
| 第二版 `forest_agls_r002` | 营地 C 抬高 3 米后，实际写入 3,731 个变化采样并更新 4 个 Landscape 组件的高度与碰撞。只重建 B–C 道路，A–B 道路继续复用上一版。重载后两条道路实测最大纵坡均约 11.70%，营地高程和出生点碰撞通过检查。第一版的地图文件 SHA-256 保持相同。 |
| 入口与资产 | 已核对 AGLS 角色的出生胶囊。未加载 ALCTEditor 的后台编辑器同样能够读取第一版地图，列出原生 Landscape、两条道路 Actor 和三个营地白盒标记。 |
| 回归 | 在同一 AGLS 工程重载了既有室内白盒 `blockout_lab_r002`，圆环碰撞和构件验证通过。13 项离线单元测试通过。 |

## 复现原生模块构建和探针

在 ALCT 仓库目录运行。使用预编译下载时，可以按几何操作手册直接执行探针。源码构建使用专用输出目录，UAT 会管理该目录内的构建产物。[几何操作手册](geometry-workflow.md)

```powershell
$engine = 'H:\UE5.8.4\UE_5.8\Engine'
$python = Join-Path $engine 'Binaries\ThirdParty\Python3\Win64\python.exe'
$env:ALCT_EDITOR = Join-Path $engine 'Binaries\Win64\UnrealEditor-Cmd.exe'
$plugin = (Resolve-Path 'ue/ALCTEditor/ALCTEditor.uplugin').Path
$env:ALCT_PROJECT = 'I:\AGLS v2.0.1 UE5.8\AGLS.uproject'
$projectRoot = Split-Path $env:ALCT_PROJECT
$package = Join-Path $projectRoot 'Saved/ALCT/NativePlugin'
& (Join-Path $engine 'Build\BatchFiles\RunUAT.bat') BuildPlugin "-Plugin=$plugin" "-Package=$package" -HostPlatforms=Win64 -NoTargetPlatforms -NoP4
if ($LASTEXITCODE -eq 0) { & $python -m alct blockout probe }
```

预编译版本为 0.4.0。后台命令会启用 Python 与 Geometry Scripting。需要 Landscape 时，后台命令会加载 ALCTEditor。可以把构建后的插件安装到工程 `Plugins/ALCTEditor`，也可以从 `Saved/ALCT/NativePlugin` 临时加载。
