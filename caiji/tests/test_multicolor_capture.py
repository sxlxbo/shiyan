from __future__ import annotations

import sys
import unittest
from pathlib import Path


MODULE_DIR = Path(__file__).resolve().parents[1] / "multicolor_time_validation"
sys.path.insert(0, str(MODULE_DIR))

from capture_multicolor import STATE_SEQUENCE, transition_plan  # noqa: E402


class MulticolorCaptureTests(unittest.TestCase):
    def test_transition_plan_has_independent_black_baselines(self):
        plan = transition_plan(2)
        self.assertEqual(len(plan), 12)
        self.assertEqual([item["state"] for item in plan[:6]], list(STATE_SEQUENCE))
        self.assertEqual([item["cycle_index"] for item in plan], [0] * 6 + [1] * 6)
        self.assertEqual(
            [item["role"] for item in plan[:6]],
            [
                "COLOR_RISE",
                "BLACK_RISE",
                "COLOR_RISE",
                "BLACK_RISE",
                "COLOR_RISE",
                "BLACK_RISE",
            ],
        )


if __name__ == "__main__":
    unittest.main()
