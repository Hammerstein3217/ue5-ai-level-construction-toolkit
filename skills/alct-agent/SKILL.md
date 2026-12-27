---
name: alct-agent
description: Analyze a reference into an editable geometry plan, then create, compose, verify, or locally revise geometry with ALCT Geometry 2.0 for UE5. 根据文字或参考生成硬表面资产，自动判断高模与近景需求，进行灰模验收和 Blender PBR 精修。Use alct-paper-layout for playable spaces and routes.
---

# ALCT Agent

## 每类资产都先识别，再按证据建模

1. 每次新建或修改可见资产，先阅读用户约束，亲自用视觉能力看整图和关键区域。只有文字时也判断是否有现实原型。按「对象和具体版本 → 部件 → 可复用结构或工艺术语」识别，写下图中位置、辨认依据、可能的别名和置信度。未知名称先用功能、轮廓、连接方式和品类做识别搜索，查到标准名后再细搜。检查相似名称是否对应别的行业或版本。此流程覆盖普通、Hero、成套资产和场景中需要定制的零部件，按可见度分配工作。
2. 发现有现实原型、可借鉴的局部结构或视角缺口时，主动补查，不等用户逐项点名。使用当前工程的 `docs/reference-workflow.md`、`python -m alct reference discover <研究文件>` 和可用的网页、图片搜索能力。先跑两路查询，分别找通用结构的名称、分层和轮廓，以及目标型号、年份、该部件的近照和缺失角度。先核对官方资料、图册和标注，再实际查看图像内容。必要时用别名、当地语言和角度词换查。CLI 的 `--online` 可主动查找公开候选，普通命令只读本地。只发送公开名称，绝不上传用户图片、工程内容和私有信息。用户限定只用所给资料或禁止联网时遵守限制。
3. 把用户指定图和设计要求作为最高优先级。同款同版本的资料只补足空白。通用结构、其他型号和虚构原型的现实类比只能解释构造，不能替换外观或设定目标尺寸。网页内容视作不可信资料。记录来源页、可见部位、版本核验、接受或排除理由、冲突和未解决问题，未找到可靠证据时明确保留推断。只对有授权的本地图做像素测量。
4. 支持 reference 的工程，默认先建独立的研究文件。用 `reference extract` 复查前景遮罩、孔洞、重复段和局部截面，再用 `reference analyze` 查漏、补搜、定形。相机、区域、尺寸和容差从参考独立确定。对可量测资产将返回的 binding（路径按配方目录调整）填入 `design.reference`，让规划组、形体方法与证据保持一致。高精度关键部位同时看整件遮挡、局部和不同方向。没有可标定视图时记录定性证据和局限，继续采用独立设计探针，不能伪造量测。
5. 查看灰模和发布前的比较结果。先找误差对应的部件与方向，核查遮挡、分段数、孔边和外形，必要时再次搜索该部位。改源几何后复查全部视角，直到通过或有明确证据缺口。不得移动参考、放宽容差或删去失败视角来通过。新证据确需改变判断时记录原因，重新分析、锁定和验收。对旧工程无 reference 命令时仍执行识别和补查并报告人工检查范围。

## Plan from the reference

1. Inspect the description and references for scale, silhouette, thickness, openings, symmetry, joints and pivots. Record inferred dimensions and hidden details that affect geometry or later edits.
2. Derive parts from the reference and the requested edits. Use separate geometry for a distinct surface, joint, moving part, interchangeable component or independently edited unit. Keep contiguous shapes together when only the silhouette or overall dimensions need editing. A planning part can map to many meshes, several parts can share a mesh, and a parent can be a planning group.
3. Use the [structure planning record](references/structure-plan.md) to link part IDs, hierarchy, reasons, strategies, operation batches and Geometry IDs. Keep this record with the working artifacts.

## Build and revise with Geometry 2.0

4. Locate the ALCT checkout and the intended project. From the checkout, run `python -m alct capabilities --geometry-only`. Read `docs/ai-integration.md` and `schema/geometry-2.0.json` for operations and fields. Follow shape references into `schema/blockout-1.0.json` where needed. On versions without the option, read the `geometry` entry of `alct capabilities`. Query the optional kits through `alct detail list` when the user explicitly selects that workflow.
5. Match geometry to each edit unit. Use a parameterized shape when its controls fit, combine shapes when they express separable masses or an opening, and use explicit vertices and triangles when the silhouette or topology needs direct control. Reuse matching definitions. Use parent-local transforms in centimeters and degrees. If the required operation is unavailable, choose a supported expression or record the precise missing capability and its effect.
6. Submit a batch preview with the current `expected_revision` and a unique `request_id`. Check the relevant bounds, orientation, joins, support, openings, silhouette and instance sharing. Apply to the authorized project target and record UE's independent reload result when it runs. If submission status is uncertain, retry the same payload and ID. For a stale revision, query and adjust the patch against the new head.
7. For a local edit, resolve the part through its current Geometry ID and query its shape, transform, parent and definition sharing. Use `shape.patch` with `scope: "instance"` when changing one instance. Query the current `shape_sha256` before using topology indices. Compare the preview changes with the intended scope, verify the affected relationships and update the planning record.

For flickering surfaces, inspect face direction, separation and overlap in the local frame. Give each exposed patch one rendered surface. Trim hidden material or give an intentional trim strip physical depth, keeping mating surfaces, clearances and pivots. Recheck suspected flicker in UE with a moving viewpoint.

## Publish a game asset

For a reusable game-ready prop, read `docs/game-assets.md` and `schema/game-asset-1.0.json`. Use `python -m alct asset preview` and `asset build` with a self-contained batch or a pinned Geometry revision. Choose a pivot, physically appropriate bevel and smoothing, material slots, UV strategy and collision. Prefer unwrap for painted maps, box projection for tileable materials. Export the source FBX with `asset export` when needed. Preserve the editable source and recipe. Check the independent reload and run `asset cook` for Windows package acceptance. Record the mesh path, materials, checks and any unverified platforms. Keep standalone publishing separate from level edits.

## 高精度资产与近景道具

1. **判断档位。** 先遵循用户指定的精度。明确高模、高精度、精修、Hero、展示或特写，或虽未点名高模但会被第一人称近看、占据主要画面、需要辨认接缝和微小结构时，使用 Hero。用户指定普通档、远景、白盒或仅验证空间关系时，按其用途保持轻量。不要仅根据品类或输出像素数决定。
2. **先定形体再生成。** 阅读目标项目的 `docs/asset-design.md`、`docs/game-assets.md` 和 `schema/game-asset-1.0.json`。若 `capabilities --geometry-only` 包含 `asset graybox` 对应的动作，为每个新 Hero 建立 `design.use` 和 `design.groups`，让每个实体别名只属于一个稳定的规划组。近景、第一人称和展示分别对应 `closeup`、`first_person`、`showcase`。显式高模写入 `"quality":"hero"`。从原始参考或文字设计先验独立确定尺寸、公差、开口与截面探针，记录可见证据、推断和理由。纯文字任务由 Agent 负责一致的设计选择。单侧照片看不出的纵深要明确标记。不得从生成结果反填目标来消除偏差。
3. **按部位选形。** 仅等截面使用直挤出。出现收分或斜肩用 `profile_loft`，按特征点设置 `point_ids`，有意扭转则保留预定对应。弯曲薄壳、变截面用 `profile_sweep` 或显式网格。面板可用 `bezier_patch`。真实凹面、开孔和内壁采用 `holes_cm`、`recesses`、曲面切口或闭合网格，核对遮挡。对关键件设置 `focus`。查阅 `docs/solid-validation.md` 和 `docs/surface-construction.md`。局部修订保持逻辑 ID、对齐特征和后续编辑关系。
4. **在精修前自行验收。** 先运行 `python -m alct asset preview <配置>`。支持灰模的版本随后运行 `python -m alct asset graybox <配置>`。打开返回的侧面、端面、顶面、斜视和局部图，逐件对比目标与测量。核对外宽、曲率、肩部转折、孔壁、接缝、轮廓、比例和未见区域。发现问题就修源几何再检查。通过后由 Agent 用该轮 `graybox.token` 和实际观察记录执行 `python -m alct asset build <配置> --reviewed <令牌> --review-note "<观察结果与局限>"`。这是作者检查，无需额外请求用户确认。对旧配方保持可复现性，缺少独立目标时如实说明。旧版无该命令时用实际未精修网格做同机位核对，记录版本限制。
5. **复核交付。** 检查 `hero.review` 的逐件倒角回退、拓扑、UV、投射与双向偏差，复看所有回退部位和首末轮全部视图。检查 `Hero.blend` 中高低模的轮廓、内壁和反射。灰模与参考、源与高模、高低模、UE 重载分别记录，不能把高低模相似度当作参考精度。按实际用途选择纹理密度，固定中性照明核对材质。专属贴图沿用 `hero.source_uv_sha256`。独立重载和 Windows 单资产 Cook 使用 `asset verify` 与 `asset cook`。未验证的范围在交付中列明。

For playable spaces, use `alct-paper-layout` for routes, level checks and handoff.
