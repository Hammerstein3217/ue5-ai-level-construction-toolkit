# ALCT Task Profile 规范

## 当前接口

Paper 的 `task_profile` 使用 `id@version`。`GET /api/start` 和 `GET /api/workbench` 公布默认值及配置名称。生成和独立复审共用一份场景指导。为了兼容既有工作台客户端，配置元数据中的 `detail_kits` 保留为空数组。

| 配置 | 场景指导 |
| --- | --- |
| `general@1` | 按需求组织空间、动线和可编辑几何 |
| `interior@1` | 围护、开口、室内净空、楼梯和平台 |
| `urban-block@1` | 城市规划、街区通行、铺面与标高衔接、可探索空间 |

解析优先级依次为显式请求、当前草案的 `task_profile`、`general@1`。候选通过校验后，由服务写入草案字段，并通过现有布局摘要关联审查和构建预览。未知 ID 或版本会报 `INVALID_TASK_PROFILE`。作者输出 `detail_kits` 时，返修会要求直接提交 `structures` 和 `components`。用户可显式调用 `/api/detail-kits` 或 `alct detail`，已有草案中的展开结果按普通几何读取。角色尺寸与净空来自项目量测和项目规则，`ue_build_profile` 继续控制 UE 构建合批。

## 适用边界

物体结构分析由通用 `alct-agent` Skill 完成。场景配置服务于空间布局和关卡验收。验收时按实际需要记录项目量测来源、对象 ID、实测值、阈值及结果。

城市街区配置的 `city_planning` 能力在作者生成与返修前运行 Open World City Planner 的街区规划步骤。工作台提供现状审查、规划记录和复审。城市规划由 Paper 作者和 Skill 执行。规划记录使用草案摘要保存在独立文件里，无需城市类型或权限字段进入 Paper 布局和 Geometry 2.0 数据。[工作台操作](paper-layout-ai-install.md#城市街区规划)
