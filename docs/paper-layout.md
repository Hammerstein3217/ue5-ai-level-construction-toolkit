# ALCT Paper Layout 工作台

安装与依赖检查见 [AI 代理安装与验收指南](paper-layout-ai-install.md)。在发布包或源码的根目录运行以下命令，替换为目标工程和引擎路径。浏览器打开 [本地工作台](http://127.0.0.1:8765/)。

```powershell
$UE = 'C:/Program Files/Epic Games/UE_5.8'
& "$UE/Engine/Binaries/ThirdParty/Python3/Win64/python.exe" -m alct_layout `
  --project 'D:/Projects/MyProject/MyProject.uproject' `
  --editor "$UE/Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
```

使用已登录的 Codex CLI 生成或修改布局。可用 `ALCT_CODEX` 指向 CLI 的可执行文件。文本和参考图随生成请求提交给当前会话所用的模型。纸面 JSON 导入、编辑、审查和 UE 构建可在本地直接执行。

## 设计与审查

1. 输入文字规格或叙事背景，可附 PNG、JPEG、WebP 参考图。PDF 使用本机 `pdftoppm` 读取前四页。已有结构化方案可直接导入 JSON。[数据格式](../schema/paper-layout-1.0.json) · [示例](../examples/paper_layout.json)
2. 生成前核对角色尺度。AGLS 默认使用角色蓝图与森林 R002 跑图记录中的胶囊和跑速。其他工程可输入已测数据，或用角色类路径读取 UE 默认值。估时将路点的三维距离除以选定速度，并加上显式停留时间。
3. AI 每轮读取[白盒设计与审查方法](paper-design-rules.md)，按需求约束、拓扑、空间节拍、构件及验收顺序生成。工作台使用固定 45° 正交斜俯视，拖拽平移，滚轮或按钮缩放。可打开完整外壳查看屋顶和近侧墙。路线按实际三维标高投影。结构的坐标和旋转可单独调整。项目静态网格使用尺寸代理，组件面板会标明资源和 ALCT 参数。
4. 程序复算角色尺度、真实净空采样、承托、空间留白、实体地标及动线重复。已记录项目尺度的 AGLS 工程支持按连接用途应用门洞、走廊和楼梯最低值，推荐值偏差单独提示。几何分达到 80 且无错误后，启动独立 AI 设计复核，检查需求、主线与支路、体量、引导、节奏和可验证性。结果在审查面板列出对象 ID、判断依据、修改要求及 UE 试玩任务。
5. 未通过时，将实测问题或 AI 返修意见与草案一起送回生成。默认最多三轮，每次修改重新计算几何并复核设计。仍需修正时保留草案，当前快照不能构建。AI 的审查结果保存在工程 `Saved/ALCT/paper_layout/audits`，按布局内容匹配。使用 **AI 修改** 可对改动后的草案重新走完整流程。

空间规则聚焦真实角色尺度、路径清晰、地标、可读性与实测验证。任务与战斗规则由上层设计师明确授权后处理。[关卡设计参考](https://github.com/gamedev-skills/awesome-gamedev-agent-skills/blob/main/skills/disciplines/level-design/SKILL.md)

## 序列化并构建

在 **结构详情** 选中几何组件可应用或清除白盒颜色。颜色随布局 JSON 的可选 `color_hex` 字段保存，格式为 sRGB `#RRGGBB`，工作台预览和 UE 都读取该值。颜色与同一组件的 `material_path` 二选一。UE 会对材质槽 0 应用可重复使用的颜色材质，材质保存在工程的 `/Game/ALCT/Generated/BlockoutColors/`。旧布局省略字段时沿用原有材质行为。

单击 **预览构建**，选择 **共用 ALCT Level**、**新建 Level** 或 **指定现有 Level**。查看新增、更新、重建和移除数量，勾选确认后构建。现有关卡需要保存、从前台编辑器切走，并使用不含 World Partition、子关卡或外部 Actor 包的常规 Level。

构建弹窗会显示核对目标、UE 写入与保存、重载校验、保存可编辑布局数据四个阶段，以及已经用时。进度条按已完成的阶段推进。成功后可看到关卡路径、修订号与已核对的 Actor 数量。失败时在弹窗内查看停止阶段和错误详情。

工作台由一份布局数据编译出带稳定 UUID 的结构锚点和 ALCT 组件。确认绑定布局内容、目标包指纹和修订，任一项变化时重新预览。关卡提交带批次回退与独立重载校验。对指定关卡只编辑本布局拥有的对象，现有外部 Actor 受保护。

草案通过 **保存草案** 写入工程的 `Saved/ALCT/paper_layout/drafts`，也可以导出 JSON。共用 Level 的构建源在 `Saved/ALCT/geometry/paper_*`。指定 Level 的索引和源快照在 `Saved/ALCT/paper_layout/levels`。快照同时保留布局数据与 ALCT 几何定义。

纸面检查使用有界采样。引擎重载确认生成对象、变换和碰撞配置后，角色跑图、相机、NavMesh 以及蓝图玩法仍需在目标场景里单独实测。
