# 多色时间流均值堆叠重建

这是 `../mono_time_validation/reconstruct_mono.py` 的同 RAW 多色版本。输入由
`caiji/multicolor_time_validation/capture_multicolor.py` 生成；一份 RAW 内包含：

```text
R → BLACK → G → BLACK → B → BLACK
```

分析程序只累计每次 R/G/B 亮起 Trigger 后默认 `1–40 ms` 的事件，BLACK 熄灯响应
不会进入主通道。每种颜色单独进行周期异常剔除，再使用与 mono 程序相同的逐像素
均值堆叠和 3x3 中值去噪。R/G/B 最后共用一组百分位上下限，避免分别拉伸掩盖
通道强弱差异。

```powershell
cd F:\Code\vscode\Python\shiyan\fenxi\multicolor_time_validation
python reconstruct_multicolor.py path\to\genx320_multicolor_rgb_*.raw
```

默认输出：

- `output/*_reconstruction.png`：R、G、B 灰度通道和合成 RGB 四宫格；
- `output/*_reconstruction.report.json`：各色有效/异常周期、事件量、正负事件比例、
  有效像素及三通道空间相关性。

调参原则与 mono 版本相同。窗口上限必须小于状态保持时间，否则会混入随后的
`Color→BLACK` 熄灯响应。结果是统一黑场下的相对事件响应伪彩；没有灰卡、色卡和
LED 辐照度标定时，不应解释为普通相机的绝对 RGB。
