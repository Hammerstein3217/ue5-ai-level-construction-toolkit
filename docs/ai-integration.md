# AI 调用指南

在 ALCT 完整包根目录执行 `python -m alct`。按[安装指南](geometry-workflow.md)设置 `ALCT_PROJECT` 为目标 `.uproject`，设置 `ALCT_EDITOR` 为对应版本的 `UnrealEditor-Cmd.exe`。也可以在 `geometry` 后传入 `--project` 和 `--editor`。Python CLI 无第三方 Python 依赖。

如需协助用户修改正在编辑的场景，请参照 [ALCT Live](../ue/ALCTLive/README.md) 查询当前会话、关卡和 Actor 版本。先预检计划，协作时优先使用 `--strict`。发生冲突时重新读取目标并核对用户的手工修改。网格包重载会清空编辑器撤销记录，操作前要核对影响范围。

## 命令入口

资产任务先读[参考工作流](reference-workflow.md)。Agent 主动识别部件与结构术语，核查同款和通用资料，在可标定的图像上冻结目标。禁止联网或仅限指定资料时按要求限制来源。老版本可通过 `capabilities --geometry-only` 下的 `geometry.game_asset.reference` 判断支持情况。

| 任务 | 调用 |
| --- | --- |
| 发现 Geometry 2.0 操作与形状 | `python -m alct capabilities --geometry-only` |
| 局部实物参考检索与结构查证 | `python -m alct reference discover <study.json>`，显式加 `--online` 获取网络候选 |
| 量测与对照 | `reference extract`、`reference analyze`、`reference check` |
| 读取文档修订 | `python -m alct geometry history geometry_demo` |
| 查询对象及其形状 | `python -m alct geometry query geometry_demo --id <对象名>` |
| 校验批次并预览变更 | `python -m alct geometry execute geometry_demo examples/geometry_batch.json --preview` |
| 应用批次并验证保存结果 | `python -m alct geometry execute geometry_demo examples/geometry_batch.json` |
| 使用实际 UE 碰撞查询空间 | `python -m alct geometry raycast geometry_demo 100 0 400 100 0 0` |
| 预览与发布独立 PBR 游戏资产 | `python -m alct asset preview examples/pipe_socket.asset.json`，通过后用 `asset build` |
| 高精度硬表面道具 | `python -m alct asset preview examples/reviewed_socket.asset.json`，通过后按[灰模验收](asset-design.md)执行 `asset graybox` 和带复核记录的 `asset build` |
| 验证发布结果、导出源 FBX、验证 Windows 烹制 | `python -m alct asset verify`、`asset export`、`asset cook`，均在最后追加同一资产配置文件 |

上表用 `python` 表示 Python 3.11 或与引擎一起安装的 Python 可执行文件。用可执行文件路径和参数列表调用 CLI。编排器可通过本地命令工具使用这一入口。

制作可打包静态道具时，按[游戏资产手册](game-assets.md)和[资产配置 Schema](../schema/game-asset-1.0.json)选择源几何、材质槽和碰撞。优先从独立批次或固定修订直接发布。记录输出包路径、重载结果和 Cook 依据。生成关卡中的可编辑物体仍使用 `geometry execute`。

按具体参考与编辑需求规划部位和几何单元。用 `alct-agent` Skill 的结构规划记录跟踪部位到几何实例的映射，操作批次继续使用 Geometry 2.0 Schema。用户明确选用已有构件时，使用 `alct detail list` 和 `alct detail build` 生成普通操作批次。

用户指定高精度、精修或 Hero 时选择 `"quality": "hero"`。未指定精度时根据最近观看距离与用途填写 `design.use`，近景、第一人称和展示用途自动进入 Hero。白盒和普通档沿用原流程。用户明确指定档位时优先执行。

对新 Hero 在写几何前确定各部位的证据、截面目标和可接受偏差，记录在 `design.groups`。用 `asset preview` 校验规划与几何绑定，再执行 `asset graybox` 检查 UE 源网格。作者打开所有视图、逐项比对，使用本轮令牌和观察记录执行 `asset build --reviewed <令牌> --review-note "<观察记录>" <配置>`。遇到偏差先修源几何。见[规划与验收](asset-design.md)、[扫掠与曲面](surface-construction.md)和[放样、闭壳与净空](solid-validation.md)。

[Hero 流程](game-assets.md#高精度硬表面道具)在 Blender 逐件重拓扑并将高模细节投射到低模。构建后读取 `hero.review` 指向的 `review.json`。从 `retopology` 核对高低模实际三角面数、各部件处理方式、双向采样偏差和体积变化，从 `projection` 检查投射笼和漏投情况。使用 `hero.source_uv_sha256` 时复用已有低模和 UV。

在 `Hero.blend` 中对比隐藏的 `ALCT_High` 和发布到 UE 的 `ALCT_Low`，检查轮廓、开孔和接缝。打开 UV 棋盘格图和首末轮各视角成品图，检查细节丢失、串色、法线和材质。按需修改并重新预览、构建、复看。报告中区分自动指标和实际看图结论，缺图时标明未完成目视检查。

## 数据约定

- 输入使用[几何批次 Schema](../schema/geometry-2.0.json)。每次写入提供唯一 `request_id`、当前 `expected_revision` 和有序 `ops`。把批次参数替换为 `-` 时可通过标准输入传递完整 JSON。
- 命令的标准输出为一个 UTF-8 JSON 对象，字段为 `ok`、`data`、`warnings` 和 `errors`。业务失败会返回非零退出码及 `errors[].code`。形状和执行参数通过 JSON 或命令参数传入。
- 对新的写入先运行 `--preview`。真实提交会启动 UE 保存再用独立进程重载核对。所有几何文档的产物集中在项目中的 `/Game/Levels/Testing/ALCT/ALCT_Objects`，修订源数据保存在 `Saved/ALCT/geometry`。
- 写入超时或会话中断后，使用相同的批次与 `request_id` 重试。出现 `STALE_STATE` 时先查询当前修订，出现 `EXTERNAL_EDIT` 时先核对项目中手工保存的关卡。
