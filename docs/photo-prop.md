# ALCT 双视图外观资产实验

命令 `python -m alct photo-prop <brief.json>` 接收互为对侧的白底参考图、游戏内目标长度和估计厚度。简报由使用者说明资产目标，几何由两张照片的轮廓和表面颜色生成。算法对中间体积、浅表起伏和圆边作推断。

命令行依赖 NumPy、Pillow、SciPy 和 scikit-image。UE 侧使用内置 Geometry Script。简报中的参考文件路径由调用方提供。

一次作业会产出 Content Browser 可重复引用的 Static Mesh 及材质、只含展示模型和地台的独立关卡，以及保存在 `Saved/ALCT/PhotoProp/<id>/benchmark.json` 的生成计时。新简报使用新 ID。相同输入的重试复用由照片哈希和简报指纹验证过的中间网格。

当前输出是一张封闭外观网格。照片亮度用于浅表起伏和颜色，所以中间角度受未知厚度和原照光影影响。验收时应一起查看侧面、顶面和水平正前视，以及用纯色材质检查几何的斜视图。
