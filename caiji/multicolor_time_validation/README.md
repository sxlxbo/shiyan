# 多色时间流采集

这是 `mono_time_validation` 的多色版本。它在一份 RAW 中循环：

```text
初始 BLACK → R → BLACK → G → BLACK → B → BLACK → ...
```

每次 `pixels.show()` 返回后发送一次 GPIO 17 Trigger。每种颜色都从统一黑场亮起，
不会把 `R→G` 或 `G→B` 的颜色间差分误当成单色响应。

在树莓派上运行：

```bash
cd ~/genx320_test/caiji/multicolor_time_validation
python3 capture_multicolor.py --brightness 0.20 --cycles 30
```

输出位于 `records/`，每次实验生成同名 `.raw` 与 `.json`。默认完整序列有
30 个 RGB 周期、180 次状态切换，每个状态保持 100 ms。程序会在结束后回读 RAW，
只有 Trigger 数量和周期通过校验才会把 `.partial.raw` 改名为正式 `.raw`。

接线、灯板中心 4x4 区域和安全注意事项与 `../mono_time_validation` 相同。拍摄期间
相机和物体应保持静止，并尽量隔离工频闪烁环境光。

树莓派 rp1-cfe 平台可能不提供 SDK 的 `I_TriggerIn` 控制接口。程序识别到该平台后
允许继续录制，但只有 RAW 中实际的 Trigger 数量和周期通过校验才会报告采集成功。
其他平台缺少此接口时仍会退出。
