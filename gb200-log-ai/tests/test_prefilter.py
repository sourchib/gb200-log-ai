from __future__ import annotations

import unittest

from src.ai_analyzer import infer_subsystem_offline, offline_l1_steps
from src.prefilter import score_line


class OneKeyLogTriageTests(unittest.TestCase):
    def test_prefilter_detects_link_fan_and_power_rail_signals(self) -> None:
        cases = {
            "InfiniBand port state down": "port state down",
            "Link Status: Down": "Link Status: Down",
            "FAN3 Lower Critical 0 RPM": "fan",
            "SYS0_12V low voltage": "SYS0_12V",
            "PSU2 Input Lost": "input lost",
        }

        for line, expected_signal in cases.items():
            with self.subTest(line=line):
                score, signals = score_line(line)
                self.assertGreaterEqual(score, 9)
                self.assertTrue(any(expected_signal.lower() in signal.lower() for signal in signals))

    def test_offline_diagnosis_selects_component_specific_next_steps(self) -> None:
        self.assertEqual(infer_subsystem_offline(["SYS0_12V low"]), "BMC_POWER_THERMAL")
        self.assertEqual(infer_subsystem_offline(["InfiniBand link down"]), "NVLINK_FABRIC")
        steps = offline_l1_steps("GPU_COMPUTE")
        self.assertTrue(any("nvdebug" in step for step in steps))
        self.assertTrue(any("dcgmi" in step for step in steps))


if __name__ == "__main__":
    unittest.main()
