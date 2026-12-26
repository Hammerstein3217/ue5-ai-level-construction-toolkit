# ALCT Live · UE 5.8 场景协作

在 UE 编辑关卡时，你可以继续控制视口，用本机 CLI 或让 AI 查询选中的 Actor、从独立相机截图、预检摆放计划，再按需提交。插件只在编辑器中运行，不会自动保存地图。

## 安装和升级

1. 关闭要安装插件的项目。下载 [ALCT v0.10.0](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.10.0) 中的 `ALCTLive-v1.1-UE5.8.4-Win64.zip`，解压到项目的 `Plugins` 目录。最终路径应为 `<项目>/Plugins/ALCTLive/ALCTLive.uplugin`。预编译版本对应 Win64、UE 5.8.4、编辑器 BuildId `55116800`。
2. 其他引擎构建请把源码包中的 `ue/ALCTLive` 复制到同一位置，用目标引擎编译编辑器模块。源码安装和预编译安装二选一。升级前备份旧插件目录，避免混用不同构建的 DLL。
3. 在 **Edit → Plugins** 中启用 **ALCT Live** 并重启项目，打开要编辑的关卡。在项目根目录执行下列命令。启动器默认使用 `%ProgramFiles%\Epic Games\UE_5.8` 自带的 Python。自定义安装目录可以先执行 `$env:ALCT_UE_ROOT = 'D:\Unreal\UE_5.8'`。也可用 Python 3.10+ 运行 `live.py`，从仓库直接运行时在子命令前加 `--project <项目根目录>`。
4. 先用 `status` 确认会话，再用 `preview` 核对计划。协作时建议给 `preview` 和 `apply` 都加 `--strict`，避免改动正被选中或在读取后发生变化的 Actor。

## 查询与截图

```powershell
$live = ".\Plugins\ALCTLive\live.cmd"
& $live status
& $live selected
& $live list --filter DemoWall
& $live shot --eye -400 -250 180 --aim 0 0 100 --fov 98
```

`status` 读取心跳。多个编辑器同时打开同一项目时，在命令名前加 `--pid 进程号`。list 匹配标签、文件夹或类名。min/max 为世界空间包围盒。shot 返回 1280×720 PNG 路径，可加 `--unlit` 查看暗区。它使用独立场景捕获，曝光、时间累积和编辑器视口可能有差异。捕获和首次载入资产可能短暂卡顿。

## 提交一批摆放

下例只预检，去掉注释才会写入。坐标采用世界空间 UU，rpy 为 Roll、Pitch、Yaw，单位为度。mesh 传静态网格体包路径，去掉末尾的点和对象名。

```powershell
$s = & $live status | ConvertFrom-Json
$plan = @{world=$s.world; ops=@(
    @{op="spawn"; mesh="/Engine/BasicShapes/Cube"; label="DemoWall"; at=@(0,0,100); scale=@(3,0.2,2)}
)}
$plan | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 ".\Saved\plan.json"
& $live preview ".\Saved\plan.json" --strict
# & $live apply ".\Saved\plan.json" --strict
```

预检检查参数、包存在性和当前对象状态。载入网格、检查网格类型发生在实际提交时。每批最多 512 条，单帧最多 4 条，目标预算 3 毫秒，单条复杂操作仍可能超时。首个错误会停下，`processed` 表示已完成条数，`failed_index` 从 0 开始。新物件放在 `ALCTLive/<任务号前八位>`。插件不保存关卡。

## 修改与冲突

从 list 或 selected 获取 world、id 和 version，保留当时的值。下例对唯一选中的 Actor 生成一份向上移动 10 UU 的预检。此示例有意编辑当前选中项，使用默认模式。若需严格检查，先取消选择并用 `list` 获取最新版本，再给预检和提交加上 `--strict`。

```powershell
$s = & $live selected | ConvertFrom-Json
if ($s.actors.Count -ne 1) {throw "请只选中一个物件"}
$a = $s.actors[0]
$pos = @($a.at)
$pos[2] += 10
$plan = @{world=$s.world; ops=@(@{op="move"; id=$a.id; version=$a.version; at=$pos})}
$plan | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 ".\Saved\move.json"
& $live preview ".\Saved\move.json"
# & $live apply ".\Saved\move.json"
```

- move 可改 at、rpy、scale。未提供的字段保留实际提交时的值。每个字段按整个三维向量覆盖。默认允许修改选中或快照后改动的 Actor。执行前统一用橙色边界框提示约 1.25 秒。视口需看得到该区域，游戏视图可能隐藏提示。
- 查看结果的 overlap 和 changes。was_selected、changed_since_read 及 previous_at / previous_rpy / previous_scale 用于核对重叠修改。版本根据变换、标签、网格、层级信息和编辑器属性事件推断，无法识别所有绕过编辑器通知的内部改动。加 `--strict` 可拒绝选中或版本不同的 Actor。
- 拖动、活动事务、模拟、PIE 和模态窗口会延后修改。已锁定、附着、带子 Actor、不可编辑的对象受保护。重载地图、切换当前编辑层或重启后，请获取新快照。
- `history` 列出当前会话写入任务。用 `undo 任务号` 逆序回退指定 apply 已完成的部分。若目标被选中或后续又有修改会停下，先检查返回结果。撤销基于当前编辑器会话和关卡，切换编辑层或重启后失效。UE 自身的 Ctrl+Z 仍按全局操作顺序撤销。
- `pause` 和 `resume` 作为队列命令暂停或恢复后续写入。需要终止执行中的任务时用 `cancel 任务号`，再用 `result 任务号` 确认。全局选项 `--detach` 立即返回任务号，`--timeout 90` 调整等待秒数，默认 45 秒。超时后检查结果再决定是否重试。

## 范围与数据

通信仅使用本项目的 `Saved/ALCTLive/<进程号-会话号>/`。目录中保留请求、回执、场景快照和截图，请仅允许可信本地用户写入。每次启动使用新目录，旧请求不会重放。可在启动 UE 时加 `-NoALCTLive` 暂停加载队列。CLI 不执行任意 Python 或控制台命令。当前版本支持放置静态网格体、修改独立 Actor 的变换和更新已有静态或骨骼网格，不包含蓝图逻辑编辑、任意组件属性写入或跨机器同步。

## 原位更新网格（1.1）

`status` 返回 `mesh_update: true` 时可用。只输入可信、已验证、由同版本 UE 保存的单文件网格包，源网格在测试工程中应具有与目标相同的 /Game 包路径及类型。文件上限 256 MiB。不会导入 FBX、自动迁移依赖或保存关卡。先在测试工程检查依赖、材质、骨架和动画的兼容性。

```powershell
$live = ".\Plugins\ALCTLive\live.cmd"
$mesh = "/Game/Props/SM_Chair"
$src = "D:\MeshTest\Content\Props\SM_Chair.uasset"
& $live update-mesh $mesh $src --preview
$r = & $live update-mesh $mesh $src | ConvertFrom-Json
$r
# 仅在需要恢复且 changed=true 时使用
# & $live restore-mesh $r.job --preview
# & $live restore-mesh $r.job
```

- 预检列出当前世界直接引用网格的组件和所属 Actor。更新前会高亮这些 Actor，其他关卡引用同一网格时也会看到新版。相同文件返回 `changed=false`，不重载。
- **UE 重载包会清空编辑器的 Ctrl+Z 历史**。预检的 `resets_editor_undo` 表示实际提交时是否会触发重载。插件会尝试恢复仍然有效的选中对象，期间可能有短暂停顿。
- 插件拒绝未保存的目标网格、只读目标、拆分包和校验失败的文件。检查包路径、类型及注册表中的骨架标签，无法保证依赖和绑定兼容。
- 同会话可按任务号恢复，会检查文件是否被再次修改。跨会话可将原任务结果中 `backup` 指向的文件复制为原名 .uasset，再用 update-mesh 恢复。备份位于 Saved/ALCTLive 会话目录。超时先用 result 查询，取消无法中断已经开始的文件替换。
