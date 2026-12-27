# Paper Layout 安装与验收指南（AI 代理）

本指南面向需要在用户机器上安装 Paper Layout、验证工具能力并协助生成白盒的 AI 代理。工作台运行在 Windows 主机上，目标工程和 Unreal Editor 必须可由该主机访问。

## 1. 获取发布包

在 [ALCT v0.11.0 发布页](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.11.0) 下载 `ALCT-Paper-Layout-v0.11.0-source.zip` 和 `SHA256SUMS.txt`，校验后解压。

```powershell
$ReleaseDir = 'D:/Downloads/ALCT-v0.11.0'
$Name = 'ALCT-Paper-Layout-v0.11.0-source.zip'
$Archive = Join-Path $ReleaseDir $Name
$Expected = (Get-Content -LiteralPath (Join-Path $ReleaseDir 'SHA256SUMS.txt') |
    Where-Object { $_ -like "*  $Name" } | Select-Object -First 1) -split '\s+' | Select-Object -First 1
if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash -ne $Expected) {
    throw 'ALCT archive hash mismatch.'
}
Expand-Archive -LiteralPath $Archive -DestinationPath 'D:/Tools'
Set-Location -LiteralPath 'D:/Tools/ALCT-Paper-Layout-v0.11.0'
```

源码包包含工作台、UE 构建脚本、插件源码、Skill、规则与测试。要在打开的 UE 场景中和 AI 协作，可另外安装 [ALCT Live](../ue/ALCTLive/README.md)。发布独立静态道具请参阅 [PBR 游戏资产手册](game-assets.md)。需要已编译的地形插件时，可从 [v0.6.0](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.6.0) 下载与 UE 5.8.4 Win64 对应的 ALCTEditor。其他引擎构建的适配要求见[几何操作手册](geometry-workflow.md)。

## 2. 检查依赖

确定目标 `.uproject`、对应 UE 的 `UnrealEditor-Cmd.exe` 和 Python 3.11。推荐使用同一 UE 安装中的 Python。已验证环境为 Windows、UE 5.8.4 和 AGLS v2.0.1。

```powershell
$UE = 'C:/Program Files/Epic Games/UE_5.8'
$Project = 'D:/Projects/MyProject/MyProject.uproject'
$Python = "$UE/Engine/Binaries/ThirdParty/Python3/Win64/python.exe"
$Editor = "$UE/Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
foreach ($Path in @($Project, $Python, $Editor)) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "File not found $Path" }
}
& $Python --version
& $Python -m alct capabilities
& $Python -m unittest discover -s tests -q
```

需要 **AI 生成** 或 **AI 修改** 时，安装并登录 Codex CLI。可通过 `codex --version` 和 `codex login status` 检查。CLI 缺少登录态时，由用户在自己的会话中执行 `codex login`。可执行文件不在 `PATH` 时，用 `$env:ALCT_CODEX = 'D:/Tools/codex.exe'` 指向本机安装。需要导入 PDF 参考时，用 `Get-Command pdftoppm` 检查转换器。导入和构建布局 JSON 可离线执行。[Codex CLI 官方文档](https://developers.openai.com/codex/cli/)

```powershell
codex --version
codex login status
codex exec --help | Select-String 'ephemeral|ignore-user-config|skip-git-repo-check|output-last-message'
```

## 3. 启动并验证工作台

在 Windows 源码目录运行以下命令，安装桌面工作台和资产库。升级前请关闭这两个窗口，并停止自己单独启动的旧版 ALCT 服务。安装后双击桌面的 **ALCT Paper Layout** 快捷方式即可打开，默认使用端口 8768。

```powershell
.\Install-WorkbenchShortcut.ps1 -Project $Project -Editor $Editor
```

需要从终端单独验证后端时，可使用另一个端口。

```powershell
& $Python -m alct_layout --project $Project --editor $Editor --port 8765
```

保持该进程运行，在另一个终端检查项目名称和内置示例。浏览器中可在 **角色尺度** 读取工程角色蓝图数据或输入实测值。需要测算路线用时，应使用目标角色实测移动速度。

```powershell
$Base = 'http://127.0.0.1:8765'
$Info = Invoke-RestMethod "$Base/api/start"
$Info.project
$Info.example.id
```

确认 `project` 对应目标工程，`example.id` 为 `sluice_station`。浏览器打开 [本地工作台](http://127.0.0.1:8765/)，检查三维透视、环绕与平移、动线和结构参数。可选中 **主泵组** 的构件，检查 JSON 中的 `color_hex` 和预览配色。

## 4. 执行 AI 工作流

1. **记录输入与范围。** 给出目标区域、相邻关系、需要保持的草图边界和角色尺度。将未确认的尺寸记为假设。
2. **使用工作台生成和审查。** 默认以包内的[设计审查方法](paper-design-rules.md)生成布局。评审指出具体区域、结构或动线问题时，使用该草稿继续修改。保留最新版布局、评分、六项审查结果及 UE 试玩任务。
3. **给用户预览并确认。** 核对一个目标 Level，预览新增、移动、重建和移除数量。构建确认与当前布局和目标绑定。改变其中任一项后重新预览。
4. **使用工作台构建。** 从 **确认并构建** 执行序列化和 UE 写入。用户需要用另一草案替换整个目标时，在 **覆盖已有 Level**（`mode: "replace"`）中明确确认，施工前会备份原关卡包和施工索引。等到重载校验成功，再向用户汇报包路径、修订、Actor 数量和需要实机跑图的项目。
5. **交接可编辑源。** 用 **保存草案** 或 **下载 JSON** 保留布局，保留工程中的 `Saved/ALCT` 修订和校验记录。查看结构数学表达或进行局部改动时复用这些数据。

### 可选的本机接口

代理可通过工作台界面操作，也可使用已启动工作台的本机 JSON 接口。`GET /api/start` 提供会话键、项目名、默认角色尺度和示例。后续请求用 `X-ALCT-Key`，写请求同时携带工作台 `Origin`。会话键只用于本机请求，切勿在日志或对话里回显。

| 请求 | 数据及结果 |
| --- | --- |
| `POST /api/review` | `{layout}`，返回 `passed`、`score` 与问题清单 |
| `POST /api/scene` | `{layout}`，返回用于预览的网格和实例 |
| `GET /api/workbench` | 返回工作台状态、配置元数据，以及供主动选用的 `detail_kits` 完整目录 |
| `POST /api/detail-kits` | `{layout, detail_kits}`，返回带可编辑构件的 `{layout}`。可继续审查、预览及保存 |
| `POST /api/terrain` | `{layout, recipe? , source? , patches?}`，用生成配方或 R16 数据建立地形，或追加局部补丁。返回布局和实际网格 |
| `POST /api/terrain/read-level` | `{layout, map}`，读取已保存 Level 的原生 Landscape，返回作业 ID。完成后返回更新的 `layout`、手工采样数、源类型和关卡文件摘要 |
| `POST /api/terrain/compose` | `{heightfield}`，返回组合底图、整地和手工层后的 16 位 `heightmap_r16` |
| `POST /api/author` | `{brief, metrics, attachment?, current?, task_profile?}`，启动直接生成或返修可编辑几何，返回 `job` |
| `POST /api/save` | `{layout}`，保存草案，返回本机路径和可直接打开的相对地址 `url` |
| `GET /api/drafts` | 返回本工程已保存的 Paper Layout 草案列表 |
| `GET /api/drafts/{id}` | 返回指定的草案 `{layout}` |
| `POST /api/city-plan` | 以城市街区配置审查 `{current, brief?, attachment?, metrics?, task_profile?}`，返回 `job` |
| `POST /api/preview` | `{layout, map, mode}`，返回变更数及 `approval`，本步不写 Level |
| `POST /api/build` | 用户确认后提交 `{layout, map, mode, approval}`，返回 `job` |
| `GET /api/job/{job}` | 轮询 `running`、`done` 或 `failed`。构建任务提供当前阶段及结果或错误 |

在 **任务配置** 选择通用关卡、室内关卡或城市街区。`/api/start` 返回配置选项和项目角色尺度。API 可传 `general@1`、`interior@1` 或 `urban-block@1`。省略时，返修沿用 `current.task_profile`，新草案与无配置的历史草案使用 `general@1`。作者结果在布局中保存配置版本。需要使用指定构件时，先读取 `/api/workbench` 的目录，再用 `/api/detail-kits` 主动添加。展开的几何可按普通草案返修和保存。[任务配置规范](ALCT-Task-Profile-Spec.md)

### 城市街区规划

- **生成或修改街区。** 选择 **城市街区**，填写范围、必须保留的地标、尺度和编辑要求，再点 **生成布局** 或 **AI 修改**。规划阶段记录保留条件、未知项、依据、修改和验证方式。作者据此出图，独立复审用实际铺面、建筑边界、入口和动线检查规划是否落实。
- **只审查现有草案。** 打开草案并选择 **城市街区**，点击 **审查现有街区规划**。可以在需求框里限定范围。规划记录显示在 **审查评分**，草案和 UE 关卡的写入仍由原有操作控制。
- **重开证据。** 作业结果为 `{city_plan}`（现状审查）或 `review.city_plan`（生成、返修）。规划记录保存在 `Saved/ALCT/paper_layout/city_plans/<布局摘要>.json`。重开同一草案后，`/api/review` 会返回相应记录。记录包含其输入摘要、规划模式和 UE 验证状态。布局变化后，请重新核对对应快照。

工作台随源码附带 Open World City Planner 的评审与白盒验证参考，固定在 `0dcb468dd2ca94f16b18a2427aa8a76715c79643`，按 MIT 许可使用。完整城市历史、阵营、来源台账和离线交互地图仍由 Codex 的城市规划 Skill 按任务需要交付。纸面记录的引擎验证状态为 `not_run`。[上游 Skill](https://github.com/Hammerstein3217/open-world-city-planner/tree/0dcb468dd2ca94f16b18a2427aa8a76715c79643/skills/open-world-city-planner) · [MIT 许可](references/open-world-city-planner/LICENSE)

### 构建与地形

`mode` 可取 `shared`、`new`、`existing`、`replace`。`map` 使用 UE 长包名 `/Game/...`，共用模式从 `/api/start` 的 `shared` 字段取得目标。以下命令只检查内置示例，适合安装后自动验收。

```powershell
$Headers = @{ 'X-ALCT-Key' = $Info.key; Origin = $Base }
$Body = @{ layout = $Info.example } | ConvertTo-Json -Depth 100 -Compress
$Review = Invoke-RestMethod "$Base/api/review" -Method Post `
    -Headers $Headers -ContentType 'application/json; charset=utf-8' -Body $Body
if (-not $Review.passed) { throw 'Bundled example did not pass paper review.' }
$Review | Select-Object passed, score
```

若目标 AGLS 工程有与示例不同的角色尺度，先按项目实测数据调整草案，再重跑审查。

`/api/detail-kits` 使用[同一套 ALCT 构件参数](geometry-workflow.md#生成灰盒构件)，每条额外填写 `region`。公寓模板按实际房间拆分走廊和楼板。默认 `entry: true`，入口在本地 `−Y`。长度和深度沿 `X`、`Y`，单层完成面为 Z。`room_regions` 可将 `fl`、`fr`、`rl`、`rr`、`hall`、`ent` 分别映射到草案中的前左、前右、后左、后右、走廊和门厅区域。`ent` 仅在有入口时生成。墙体沿用套件 ID，楼板追加 `_fl` 等后缀，屋面追加 `_roof`。`stair_opening` 可在走廊端部预留 300 × 160 cm 的真实洞口，楼梯、平台和护栏按现场空间设计。套件展开为普通可编辑结构，草案可通过现有入口重开。

在新关卡的生成需求中写明地块尺寸、要保留的高低点和希望的水平采样间距，AI 可以提交高度图配方。工作台把配方烘焙为 16 位 R16 数据，连同配方保存入草案。在 **地形高度图** 中可导入外部 `.r16`、查看实际间距或导出当前底图。构建后的原生 Landscape 用 `ALCT_Manual` 层处理 UE 手工雕刻。地形重建的预览会指出手工采样和与本次修改重叠的采样。详细坐标、网格和写入规则见[高度图流程](geometry-workflow.md#16-位高度图与手工雕刻)。

在 **地形高度图** 输入 UE 的 `/Game/...` 包路径，然后点 **从关卡读取地形**。该操作读取磁盘上已保存的高程，更新当前 Paper 预览。确认后可保存草稿，或通过 **预览构建** 将其写入新关卡。读取和保存草稿均与 UE 写入分开。ALCT 托管地形会分开保留生成层与手工层，Paper 预览和 **导出合成图** 显示两层的合成高程。支持范围与其他 Landscape 的量化方式见[高度图流程](geometry-workflow.md#16-位高度图与手工雕刻)。

## 5. 常见故障

| 现象 | 处理方式 |
| --- | --- |
| 无法运行 `python -m alct_layout` | 在解压后包含 `alct_layout/` 的目录启动，并核对 Python 版本 |
| 端口占用 | 选一个可用的 `--port`，用工具打印的地址打开浏览器 |
| 找不到 Codex 或无法完成设计自查 | 检查 CLI 版本、本机登录状态和 `ALCT_CODEX` 路径。生成任务出错时保留草案与反馈 |
| 大型草案生成或复审耗时较长 | 工作台会等待 Codex CLI 退出。可通过 `GET /api/job/{job}` 查看当前阶段和最终结果 |
| `STALE_APPROVAL` 或目标被编辑器占用 | 保存目标关卡、切换到另一个关卡，然后重新预览和确认 |
| UE 构建失败 | 查看弹窗内停止阶段及 UE 日志路径。按日志核对项目、引擎路径、插件与目标 Level 类型后重试 |

交付时报告实际完成的验证范围。纸面审查是几何与设计检查，UE 重载核对的是已保存关卡，角色通行和相机表现由单独的引擎试玩确认。

## Studio 资产库与 CLI

在 UE 内容浏览器中复制 Static Mesh 的引用，在 Studio 左侧点「资产库 → 添加工程资产」。也可直接粘贴 `/Game/…` 包路径。首次登记由 UE 后台读取本地网格，工作台缓存预览几何；构建引用原工程资产与材质。蓝图和骨骼网格暂不支持。

从工程根目录运行。将下方的 JSON 路径和 Static Mesh 路径换成自己的资产。

```powershell
.\Saved\ALCT\Desktop\alct-cli.cmd asset-publish .\my-assets\fixture.json
.\Saved\ALCT\Desktop\alct-cli.cmd asset-add /Game/AdvancedLocomotionV4/Environment/Meshes/Complex_Crate
.\Saved\ALCT\Desktop\alct-cli.cmd asset-list
```

CLI 或 AI 可生成一个包含 `id`、`label`、`components` 的文件。各组件使用 Paper Layout 原有的局部坐标（厘米）、欧拉角、材质和 ALCT shape。发布会先编译验证；同 ID 再发布会更新之后拖入的实例。可在已打开的工作台中看到新增条目。

将条目拖至可见地板或构件。实例底部对齐鼠标命中的表面。用移动轴、旋转环或结构详情中的精确数值调整位姿，然后保存草案。每个实例有自己的结构、稳定构件 ID 和构建分组，局部形状随草案保存。工程网格依赖对应的 UE 包。资产库位于工程的 `Saved/ALCT/paper_layout/library`。
