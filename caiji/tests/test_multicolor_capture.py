from __future__ import annotations

import sys
import unittest
from unittest.mock import Mock
from pathlib import Path


MODULE_DIR = Path(__file__).resolve().parents[1] / "multicolor_time_validation"
sys.path.insert(0, str(MODULE_DIR))

from capture_multicolor import STATE_SEQUENCE, transition_plan, configure_external_trigger  # noqa: E402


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


    def test_rp1_cfe_without_trigger_facility_can_record(self):
        device = Mock()
        device.get_i_trigger_in.return_value = None
        device.get_i_hw_identification.return_value.get_integrator.return_value = "rp1-cfe"
        configure_external_trigger(device)

    def test_other_platform_without_trigger_facility_is_rejected(self):
        device = Mock()
        device.get_i_trigger_in.return_value = None
        device.get_i_hw_identification.return_value.get_integrator.return_value = "other"
        with self.assertRaisesRegex(RuntimeError, "Trigger In"):
            configure_external_trigger(device)

    def test_available_trigger_facility_is_enabled(self):
        device = Mock()
        trigger = device.get_i_trigger_in.return_value
        trigger.enable.return_value = True
        configure_external_trigger(device)
        trigger.enable.assert_called_once_with(0)
        trigger.enable.return_value = False
        with self.assertRaisesRegex(RuntimeError, "无法启用"):
            configure_external_trigger(device)


if __name__ == "__main__":
    unittest.main()
