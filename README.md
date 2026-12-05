# ALCT for Unreal Engine 5

**AI Level Construction Toolkit** 将白盒表示为可查询、可编辑、可重新构建的几何数据。它提供两层工具。几何内核负责创建、查询、编辑和保存 UE 几何。Paper Layout 工作台负责把关卡需求转成布局，组织审查，并在用户确认后调用内核构建关卡。

## 下载与安装

| 入口 | 适用场景 | 安装资料 |
| --- | --- | --- |
| **Paper Layout v0.6.0** | 从参考图制作可审查的 UE 白盒，双向读写地形高度图 | [下载发布包](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.6.0) · [AI 代理安装与验收](docs/paper-layout-ai-install.md) |
| **ALCT 几何命令行** | 通过 JSON 批次编辑结构、曲面、拓扑与地形 | [操作手册](docs/geometry-workflow.md) · [AI 调用指南](docs/ai-integration.md) |
| **ALCTEditor 原生模块** | 在支持的引擎构建中使用 Landscape 等原生扩展 | [UE 5.8.4 / Win64 插件包](https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit/releases/tag/v0.6.0) |

Paper Layout 发布包包含工作台、内核、UE 脚本桥、预编译的 ALCTEditor、示例与文档。已验证的环境为 Windows、Python 3.11、UE 5.8.4 和 AGLS v2.0.1。工作台的白盒构建通过 UE 自带的 Python Script Plugin 和 Geometry Scripting 执行。AI 生成和返修使用已登录的 Codex CLI，PDF 参考图需要 `pdftoppm`。导入 JSON、预览和构建可在本地直接执行。

解压后在 `README.md` 所在目录运行以下命令，将路径替换为本机安装位置。在浏览器打开 [Paper Layout 工作台](http://127.0.0.1:8765/)。

```powershell
$UE = 'C:/Program Files/Epic Games/UE_5.8'
$Project = 'D:/Projects/MyProject/MyProject.uproject'
$Python = "$UE/Engine/Binaries/ThirdParty/Python3/Win64/python.exe"

& $Python -m alct_layout --project $Project --editor "$UE/Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
```

## Paper Layout 工作流

1. **定义需求和角色尺度。** 提供文字或参考图，或导入结构化 JSON。确认角色胶囊、跑速、台阶和坡度，用实际尺寸建立区域、连接及路线。
2. **生成并审查布局。** 程序复算净空、承托、尺寸和动线，随后由 AI 独立检查需求、主线与支路、体量、引导、节奏及可验证性。意见附结构或路段 ID，生成流程可按意见返修，默认最多三轮。
3. **检视构件。** 从固定 45° 斜俯视角拖动和缩放，查看结构、组件、ALCT 表达式和流程估时。组件支持 `color_hex`，配色随布局保存，并用于 UE 构建。
4. **预览并确认构建。** 选择共用关卡、新建关卡或指定现有关卡。预览显示对象变更，确认后在一个目标 Level 中构建。工作台显示写入、重载校验及保存源数据的进度。
5. **进入 UE 验收。** 构建结果提供目标路径和 Actor 校验数量。角色跑图、镜头、NavMesh 以及玩法仍需在目标工程验证。

快速试用可从工作台内置的**水闸检修站**开始，检查回梯、封闭外壳、泵组拆件和组件配色。写入现有目标时使用单一、非 World Partition 的 Level，并先从前台编辑器切出该关卡。ALCT 根据布局 ID 跟踪对象归属。保留 `Saved/ALCT` 中的布局及修订数据，便于后续查询和构建。

在 **地形高度图** 中可导入 16 位 R16 文件，也可从已保存的 UE Level 读取 Landscape。ALCT 托管地形会分开保留生成层和手工雕刻层，通过 **预览构建** 可将两层还原到新关卡。已支持的网格和坐标要求见[高度图流程](docs/geometry-workflow.md#16-位高度图与手工雕刻)。

## 技术资料

| 文档 | 内容 |
| --- | --- |
| [Paper Layout 操作手册](docs/paper-layout.md) | 输入格式、角色数据、预览、构建与源数据目录 |
| [白盒设计与审查方法](docs/paper-design-rules.md) | 设计顺序、六项审查标准及参考资料 |
| [Paper Layout schema](schema/paper-layout-1.0.json) · [示例](examples/paper_layout.json) | 区域、路线、结构和组件的可编辑数据 |
| [几何操作 schema](schema/geometry-2.0.json) | 参数形体、放样、SDF、形变、网格和地形操作 |
| [内核规格](docs/spec.md) · [能力与验证矩阵](docs/kernel-audit.md) | 内核边界、开发规格与验收记录 |

```powershell
& $Python -m alct capabilities
& $Python -m unittest discover -s tests -q
```

工作台仅监听本机回环地址。启动 AI 生成时，提供的文本及参考图会交给已配置的 Codex CLI 处理。关卡提交、项目资产读写和源数据保存由本地 UE 工程完成。
