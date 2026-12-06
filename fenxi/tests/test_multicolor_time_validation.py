from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np


MODULE_DIR = Path(__file__).resolve().parents[1] / "multicolor_time_validation"
sys.path.insert(0, str(MODULE_DIR))

from reconstruct_multicolor import (  # noqa: E402
    build_light_trigger_layout,
    fuse_color_responses,
    robust_valid_cycles,
)


class MulticolorTimeValidationTests(unittest.TestCase):
    def test_light_trigger_layout_is_rgb_per_cycle(self):
        transitions = np.arange(12, dtype=np.int64) * 100_000
        triggers, labels, cycles = build_light_trigger_layout(transitions, 2)
        np.testing.assert_array_equal(
            triggers,
            np.asarray([0, 200_000, 400_000, 600_000, 800_000, 1_000_000]),
        )
        self.assertEqual(labels.tolist(), list("RGBRGB"))
        self.assertEqual(cycles.tolist(), [0, 0, 0, 1, 1, 1])

    def test_mean_fusion_preserves_non_repeating_sparse_edges(self):
        labels = np.tile(np.asarray(tuple("RGB")), 3)
        positive = np.zeros((9, 1, 3), dtype=np.uint32)
        negative = np.zeros_like(positive)
        for cycle, sample_index in enumerate((0, 3, 6)):
            positive[sample_index, 0, cycle] = 1
        for sample_index in (1, 4, 7, 2, 5, 8):
            positive[sample_index, 0, 0] = 1
        totals = (positive + negative).sum(axis=(1, 2))
        responses, valid = fuse_color_responses(
            positive, negative, totals, labels, use_median_filter=False
        )
        self.assertTrue(valid.all())
        np.testing.assert_allclose(
            responses["R"], np.asarray([[1 / 3, 1 / 3, 1 / 3]], dtype=np.float32)
        )

    def test_outlier_rejection_is_per_color(self):
        totals = np.asarray([10, 11, 9, 10, 100], dtype=np.uint64)
        valid = robust_valid_cycles(totals)
        self.assertEqual(valid.tolist(), [True, True, True, True, False])


if __name__ == "__main__":
    unittest.main()
