# Hero 的局部倒角与表面验收

使用 [游戏资产流程](game-assets.md) 构建 Hero 时，可在 `finish.part_bevels` 中按对象别名覆写倒角参数。别名与 `slots` 的键相同。未列出的对象沿用全局设置。局部字典中省略的字段也继承全局设置。

```json
{
  "finish": {
    "bevel_cm": 0.1,
    "bevel_angle_deg": 45,
    "bevel_segments": 3,
    "part_bevels": {
      "thin_trim": {"bevel_cm": 0.03, "bevel_segments": 2},
      "embossed_mark": {"bevel_cm": 0}
    }
  }
}
```

倒角宽度使用厘米。这里控制每件的锐边角度、请求偏移和分段数。Blender 会限制重叠，局部实际偏移可能小于记录的输入值。需要指定某一条边的半径时，仍应在源几何中构造曲面。

## 查看逐件处理记录

在构建结果的 `hero.review` 文件中，先查看 `parts` 中的对象，再查看 `retopology.parts` 中同名对象。

1. 每件先对 Blender 精度下的源三角形做闭合、非流形、壳嵌套和自交检查。包含壳的绕序需要逐层交替，容积按有向体积求和。穿插或非拓扑接触会使该件失败。不同对象之间仍可重叠，组合前需要另行检查装配关系。
2. 每次倒角都从原始网格开始，检查结果形体的相交、嵌套、连通性和孔数。双向采样偏差超过本次偏移的两倍时重试。优先保留分段并缩窄偏移，再尝试单段。全部失败时保留该件的源网格。`bevel_attempts` 给出失败原因，`bevel_fallback` 标出需要复看的对象，`source_to_high_max_cm` 为双向采样的最大值。
3. 低模按实际接受的倒角宽度和角度重建。重建、减面、保留或重用已有 UV 后，低模仍需通过实体检查。比较 `high_topology` 与 `low_topology` 中的 `shells`，每项依次为嵌套深度、亏格。比较 `max_distance_cm`、`limit_cm`、`volume_ratio` 和实际面数。采样误差仅反映当前两份数字网格之间的差异。

## 检查 UV 和投射

- `unwrap` 记录投影角度、UV 岛数、扩边像素、局部重展面数、占用率、伸长与密度。新展开依次尝试 50°、30°、18°。按分辨率和岛数安排 2 至 4 像素扩边及额外半像素间距。少量折叠面可独立平铺后随所有岛重新打包。重叠、零面积、越界或图集占用率低于 10% 都会触发重试或停止。锁定布局沿用原网格和 UV。
- `projection.part_pixels` 是逐件零扩边投射覆盖。每件至少需要一个有效像素，受测像素必须全部命中正确部件。检查细小标记时需要结合最近观看距离确认像素量。像素不足时提高分辨率或拆分资产。
- `projection.maps.Normal.repair` 记录掠射法线重投与扩边处理。按低模实际 UV 足迹与切线基，在投射范围内搜索同件高模的朝前表面。扩边像素从已覆盖的邻近样点延展。没有额外输入法线时，直接沿用投射贴图。所有路径仍检查反向像素和单位长度误差。
- 自动投射失败时，可仅对失败件保留高模拓扑并重新展开、验收。最多重试两轮，`projection_retries` 记录对象和原因。手动投射笼和锁定布局不会自动改变。无法通过时查看工作目录中的 `error.json`、`projection_retries.json`（如有）及 Blender 日志。

## 独立回归

在 ALCT 源码根目录将 `ALCT_BLENDER` 设为 Blender 5.x 可执行文件路径，使用后台脚本检查含腔几何、穿插拒绝、局部覆写与退回、UV 间距和亚像素边界。

```powershell
& $env:ALCT_BLENDER --background --factory-startup --disable-autoexec --offline-mode --python-exit-code 1 --python tests/hero_geometry_blender.py
```

可在命令末尾追加 `-- "<hero.directory>"`，以实际构建目录替换占位符。脚本会重新读取源文件指纹、`Hero.blend` 和法线贴图，逐件复核高低模的相交和壳结构，并核对投射报告。
