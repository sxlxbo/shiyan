#!/usr/bin/env python3
"""用 mono 式均值堆叠重建一份多色闪烁 RAW。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


PROTOCOL = "multicolor-black-stack-v1"
COLORS = ("R", "G", "B")
STATE_SEQUENCE = ("R", "BLACK", "G", "BLACK", "B", "BLACK")
COLOR_TO_RGB = {"R": 0, "G": 1, "B": 2}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="按 R/G/B 分组堆叠 GenX320 多色闪烁响应"
    )
    parser.add_argument("raw", type=Path, help="capture_multicolor.py 生成的 .raw")
    parser.add_argument("--metadata", type=Path, help="同名 JSON；默认自动查找")
    parser.add_argument("--output", type=Path, help="输出四宫格 PNG")
    parser.add_argument("--window-start-ms", type=float, default=1.0)
    parser.add_argument("--window-end-ms", type=float, default=40.0)
    parser.add_argument("--low-percentile", type=float, default=1.0)
    parser.add_argument("--high-percentile", type=float, default=99.5)
    parser.add_argument("--no-median", action="store_true", help="关闭 3x3 中值滤波")
    parser.add_argument("--no-titles", action="store_true", help="不绘制四宫格标题")
    return parser.parse_args()


def load_metadata(raw: Path, metadata_arg: Path | None) -> tuple[Path, dict]:
    path = metadata_arg or raw.with_suffix(".json")
    if not path.is_file():
        raise RuntimeError(f"找不到元数据: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("protocol") != PROTOCOL:
        raise RuntimeError(f"协议应为 {PROTOCOL}，实际为 {data.get('protocol')!r}")
    if tuple(data.get("colors", ())) != COLORS:
        raise RuntimeError(f"颜色顺序必须为 {COLORS}")
    if tuple(data.get("state_sequence", ())) != STATE_SEQUENCE:
        raise RuntimeError(f"状态顺序必须为 {STATE_SEQUENCE}")
    cycles = int(data.get("cycles", 0))
    if cycles < 3:
        raise RuntimeError("元数据中的完整 RGB 周期少于 3")
    transitions = data.get("transitions")
    if not isinstance(transitions, list) or len(transitions) != cycles * len(STATE_SEQUENCE):
        raise RuntimeError("元数据 transitions 数量与 cycles 不一致")
    for index, item in enumerate(transitions):
        expected_state = STATE_SEQUENCE[index % len(STATE_SEQUENCE)]
        if item.get("state") != expected_state:
            raise RuntimeError(
                f"元数据 transition {index} 应为 {expected_state}，实际为 {item.get('state')!r}"
            )
        if int(item.get("cycle_index", -1)) != index // len(STATE_SEQUENCE):
            raise RuntimeError(f"元数据 transition {index} 的 cycle_index 错误")
    return path, data


def raw_reader_class():
    try:
        from metavision_core.event_io.raw_reader import RawReader
    except ImportError as exc:
        raise RuntimeError("无法导入 Metavision SDK，需在 SDK 环境分析 .raw") from exc
    return RawReader


def read_size_and_triggers(raw: Path, channel: int) -> tuple[tuple[int, int], np.ndarray]:
    reader = raw_reader_class()(str(raw))
    rises: list[int] = []
    try:
        height, width = map(int, reader.get_size())
        while not reader.is_done():
            reader.load_delta_t(100_000)
            events = reader.get_ext_trigger_events()
            for event in events:
                if int(event["id"]) == channel and int(event["p"]) == 1:
                    rises.append(int(event["t"]))
            if len(events):
                reader.clear_ext_trigger_events()
    finally:
        del reader
    return (height, width), np.asarray(rises, dtype=np.int64)


def select_trigger_sequence(
    rises: np.ndarray,
    expected: int,
    hold_us: int,
    expected_first_us: int | None = None,
) -> np.ndarray:
    """选择固定周期 Trigger；有元数据时优先用首个 Trigger 锚定。"""
    if rises.size < expected:
        raise RuntimeError(f"Trigger 上升沿不足: {rises.size}，预期 {expected}")
    if rises.size == expected:
        selected = rises
    elif expected_first_us is not None:
        starts = np.arange(rises.size - expected + 1)
        first_errors = np.abs(rises[starts] - expected_first_us)
        selected = rises[int(starts[int(np.argmin(first_errors))]) :][:expected]
    else:
        scores = []
        for start in range(rises.size - expected + 1):
            candidate = rises[start : start + expected]
            scores.append(float(np.median(np.abs(np.diff(candidate) - hold_us))))
        best = int(np.argmin(scores))
        selected = rises[best : best + expected]
    tolerance = max(20_000, int(hold_us * 0.25))
    errors = np.abs(np.diff(selected) - hold_us)
    if np.any(errors > tolerance):
        raise RuntimeError(
            f"Trigger 周期异常，最大误差 {int(errors.max())} us，容差 {tolerance} us"
        )
    if expected_first_us is not None and abs(int(selected[0]) - expected_first_us) > tolerance:
        raise RuntimeError("RAW 首个正式 Trigger 与 JSON 锚点不匹配")
    return selected


def build_light_trigger_layout(
    transitions: np.ndarray, cycles: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """从全部状态 Trigger 中取出 R/G/B 亮起 Trigger 及周期编号。"""
    expected = cycles * len(STATE_SEQUENCE)
    if transitions.size != expected:
        raise ValueError(f"状态 Trigger 应为 {expected} 个，实际为 {transitions.size}")
    positions = [i for i, state in enumerate(STATE_SEQUENCE) if state != "BLACK"]
    indices = np.asarray(
        [cycle * len(STATE_SEQUENCE) + position for cycle in range(cycles) for position in positions],
        dtype=np.int64,
    )
    labels = np.tile(np.asarray(COLORS), cycles)
    cycle_indices = np.repeat(np.arange(cycles, dtype=np.int64), len(COLORS))
    return transitions[indices], labels, cycle_indices


def accumulate_windows(
    raw: Path,
    sensor_size: tuple[int, int],
    light_triggers: np.ndarray,
    start_us: int,
    end_us: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    height, width = sensor_size
    positive = np.zeros((light_triggers.size, height, width), dtype=np.uint32)
    negative = np.zeros_like(positive)
    reader = raw_reader_class()(str(raw))
    try:
        while not reader.is_done():
            events = reader.load_delta_t(50_000)
            if not len(events):
                continue
            t = np.asarray(events["t"], dtype=np.int64)
            x = np.asarray(events["x"], dtype=np.int64)
            y = np.asarray(events["y"], dtype=np.int64)
            p = np.asarray(events["p"], dtype=np.int8)
            indices = np.searchsorted(light_triggers, t - start_us, side="right") - 1
            safe = np.clip(indices, 0, light_triggers.size - 1)
            relative = t - light_triggers[safe]
            valid = (
                (indices >= 0)
                & (relative >= start_us)
                & (relative < end_us)
                & (x >= 0)
                & (x < width)
                & (y >= 0)
                & (y < height)
            )
            pos = valid & (p == 1)
            neg = valid & (p == 0)
            if np.any(pos):
                np.add.at(positive, (safe[pos], y[pos], x[pos]), 1)
            if np.any(neg):
                np.add.at(negative, (safe[neg], y[neg], x[neg]), 1)
    finally:
        del reader
    totals = (positive.astype(np.uint64) + negative).sum(axis=(1, 2))
    return positive, negative, totals


def robust_valid_cycles(totals: np.ndarray) -> np.ndarray:
    if totals.size < 4:
        return totals > 0
    center = float(np.median(totals))
    mad = float(np.median(np.abs(totals - center)))
    if mad == 0:
        return totals > 0
    score = np.abs(totals - center) / (1.4826 * mad)
    return (score <= 5.0) & (totals > 0)


def median3(image: np.ndarray) -> np.ndarray:
    padded = np.pad(image, 1, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, (3, 3))
    return np.median(windows, axis=(-2, -1)).astype(np.float32)


def fuse_color_responses(
    positive: np.ndarray,
    negative: np.ndarray,
    totals: np.ndarray,
    labels: np.ndarray,
    use_median_filter: bool,
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """按颜色剔除异常样本，并用均值保留稀疏事件边缘。"""
    valid = np.zeros(totals.size, dtype=bool)
    responses: dict[str, np.ndarray] = {}
    for color in COLORS:
        indices = np.flatnonzero(labels == color)
        group_valid = robust_valid_cycles(totals[indices])
        valid[indices] = group_valid
        used = indices[group_valid]
        if used.size == 0:
            raise RuntimeError(f"{color} 的全部亮起周期均为空或异常")
        image = (
            positive[used].astype(np.float32) + negative[used].astype(np.float32)
        ).mean(axis=0)
        responses[color] = median3(image) if use_median_filter else image
    return responses, valid


def tone_bounds(images: list[np.ndarray], low: float, high: float) -> tuple[float, float]:
    samples = [image[np.isfinite(image) & (image > 0)] for image in images]
    samples = [sample for sample in samples if sample.size]
    if not samples:
        raise RuntimeError("选定窗口内没有可重建事件；检查照明、Trigger 和窗口参数")
    lo, hi = np.percentile(np.concatenate(samples), [low, high])
    if hi <= lo:
        lo, hi = 0.0, max(1.0, float(hi))
    return float(lo), float(hi)


def tone_map_with_bounds(image: np.ndarray, lo: float, hi: float) -> np.ndarray:
    normalized = np.clip((image - lo) / (hi - lo), 0, 1)
    normalized = np.arcsinh(5 * normalized) / np.arcsinh(5)
    return np.rint(normalized * 255).astype(np.uint8)


def image_correlation(first: np.ndarray, second: np.ndarray) -> float | None:
    a = first.astype(np.float64).ravel()
    b = second.astype(np.float64).ravel()
    if float(a.std()) == 0.0 or float(b.std()) == 0.0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def save_four_panel(
    path: Path, channels: dict[str, np.ndarray], titles: bool = True
) -> None:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("缺少 Pillow；请执行 pip install Pillow") from exc
    height, width = next(iter(channels.values())).shape
    rgb = np.zeros((height, width, 3), dtype=np.uint8)
    panels = []
    for color in COLORS:
        rgb[..., COLOR_TO_RGB[color]] = channels[color]
        panels.append(Image.fromarray(channels[color], mode="L").convert("RGB"))
    panels.append(Image.fromarray(rgb, mode="RGB"))
    if titles:
        font = ImageFont.load_default()
        for panel, label in zip(panels, ("R-Channel", "G-Channel", "B-Channel", "Merged-RGB")):
            draw = ImageDraw.Draw(panel, "RGBA")
            draw.rectangle((0, 0, width, 18), fill=(0, 0, 0, 150))
            draw.text((4, 2), label, font=font, fill=(255, 255, 255, 255))
    canvas = Image.new("RGB", (width * 2, height * 2))
    canvas.paste(panels[0], (0, 0))
    canvas.paste(panels[1], (width, 0))
    canvas.paste(panels[2], (0, height))
    canvas.paste(panels[3], (width, height))
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(path)


def run(args: argparse.Namespace) -> Path:
    raw = args.raw.expanduser().resolve()
    if not raw.is_file() or raw.suffix.lower() != ".raw":
        raise RuntimeError(f"无效 RAW 文件: {raw}")
    if not 0 <= args.window_start_ms < args.window_end_ms:
        raise ValueError("窗口必须满足 0 <= start < end")
    if not 0 <= args.low_percentile < args.high_percentile <= 100:
        raise ValueError("百分位参数无效")

    metadata_path, metadata = load_metadata(raw, args.metadata)
    channel = int(metadata["trigger_channel"])
    cycles = int(metadata["cycles"])
    hold_us = round(float(metadata["hold_ms"]) * 1000)
    end_us = round(args.window_end_ms * 1000)
    if end_us >= hold_us:
        raise ValueError(
            f"--window-end-ms 必须小于 BLACK 切换时刻 {hold_us / 1000:.1f} ms"
        )

    sensor_size, rises = read_size_and_triggers(raw, channel)
    expected = cycles * len(STATE_SEQUENCE)
    transitions = select_trigger_sequence(
        rises, expected, hold_us, int(metadata["raw_first_trigger_us"])
    )
    light_triggers, labels, cycle_indices = build_light_trigger_layout(transitions, cycles)
    start_us = round(args.window_start_ms * 1000)
    positive, negative, totals = accumulate_windows(
        raw, sensor_size, light_triggers, start_us, end_us
    )
    responses, valid = fuse_color_responses(
        positive, negative, totals, labels, not args.no_median
    )
    lo, hi = tone_bounds(
        [responses[color] for color in COLORS],
        args.low_percentile,
        args.high_percentile,
    )
    rendered = {
        color: tone_map_with_bounds(responses[color], lo, hi) for color in COLORS
    }

    output = args.output
    if output is None:
        output = Path(__file__).parent / "output" / f"{raw.stem}_reconstruction.png"
    output = output.expanduser().resolve()
    save_four_panel(output, rendered, not args.no_titles)

    channel_reports = {}
    for color in COLORS:
        indices = np.flatnonzero(labels == color)
        used = indices[valid[indices]]
        pos_total = int(positive[used].sum(dtype=np.uint64))
        neg_total = int(negative[used].sum(dtype=np.uint64))
        nonzero = int(np.count_nonzero(responses[color]))
        channel_reports[color] = {
            "cycles_expected": int(indices.size),
            "cycles_used": int(used.size),
            "cycles_rejected": int(indices.size - used.size),
            "rejected_cycle_indices": [
                int(value) for value in cycle_indices[indices[~valid[indices]]]
            ],
            "events_per_cycle": [int(value) for value in totals[indices]],
            "positive_events_used": pos_total,
            "negative_events_used": neg_total,
            "positive_fraction": pos_total / (pos_total + neg_total),
            "nonzero_pixels_after_filter": nonzero,
            "nonzero_pixel_ratio": nonzero / responses[color].size,
        }
    report = {
        "protocol": PROTOCOL,
        "method": "mono-style-mean-stack-shared-asinh",
        "raw": str(raw),
        "metadata": str(metadata_path.resolve()),
        "output": str(output),
        "sensor_size": {"height": sensor_size[0], "width": sensor_size[1]},
        "complete_rgb_cycles": cycles,
        "state_sequence": list(STATE_SEQUENCE),
        "window_us": [start_us, end_us],
        "normalization": {
            "scope": "shared-rgb",
            "low": lo,
            "high": hi,
            "percentiles": [args.low_percentile, args.high_percentile],
            "tone_map": "asinh",
        },
        "channels": channel_reports,
        "magnitude_pairwise_correlation": {
            "red_green": image_correlation(responses["R"], responses["G"]),
            "red_blue": image_correlation(responses["R"], responses["B"]),
            "green_blue": image_correlation(responses["G"], responses["B"]),
        },
        "interpretation": (
            "三通道来自同一 RAW、统一黑场和共享显示尺度；结果仍是未标定事件响应伪彩。"
        ),
    }
    report_path = output.with_suffix(".report.json")
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"多色重建完成: {output}")
    print(f"质量报告: {report_path}")
    for color in COLORS:
        item = channel_reports[color]
        print(f"{color}: 有效周期 {item['cycles_used']}/{item['cycles_expected']}")
    return output


if __name__ == "__main__":
    try:
        run(parse_args())
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(f"重建失败: {exc}") from exc
