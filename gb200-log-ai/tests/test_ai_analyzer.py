from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from src.ai_analyzer import TriageReport, analyze_with_ai, request_deka_report
from src.prefilter import LogSnippet


class DekaAnalyzerTests(unittest.TestCase):
    def test_missing_model_uses_local_prefilter_without_api_request(self) -> None:
        snippet = LogSnippet(
            source_file="gpu.log",
            start_line=10,
            end_line=12,
            score=10,
            matched_signals=["Xid 79"],
            content="10: Xid 79",
        )
        with (
            patch.dict("os.environ", {"DEKA_API_KEY": "test-key"}, clear=True),
            patch("src.ai_analyzer.request_deka_report") as api_request,
        ):
            report = analyze_with_ai("node.tar.gz", 1, [snippet])

        api_request.assert_not_called()
        self.assertIn("DEKA_MODEL belum diset", report.executive_summary)
        self.assertEqual(report.primary_subsystem, "GPU_COMPUTE")

    def test_telemetry_context_without_anomaly_does_not_raise_severity(self) -> None:
        snippet = LogSnippet(
            source_file="bmc/HMC_event.log",
            start_line=1,
            end_line=1,
            score=1,
            matched_signals=["HMC telemetry context"],
            content="1: HMC sensor status normal",
        )
        with patch.dict("os.environ", {}, clear=True):
            report = analyze_with_ai("node.tar.gz", 1, [snippet])

        self.assertEqual(report.severity, "INFO")
        self.assertIn("tidak ditemukan pola anomali", report.executive_summary)
        self.assertIn("tidak ditandai sebagai anomali", report.evidences[0].interpretation)

    def test_sends_openai_compatible_chat_request_and_parses_triage_json(self) -> None:
        report_data = {
            "archive_name": "node.tar.gz",
            "severity": "HIGH",
            "primary_subsystem": "GPU_COMPUTE",
            "executive_summary": "Xid terdeteksi.",
            "root_cause_hypothesis": "Belum pasti.",
            "affected_components": ["GPU0"],
            "evidences": [],
            "l1_verification_steps": ["Periksa log."],
            "l2_escalation_notes": "Lampirkan log.",
        }

        class FakeResponse:
            def __enter__(self) -> FakeResponse:
                return self

            def __exit__(self, *_: object) -> None:
                return None

            def read(self) -> bytes:
                return json.dumps(
                    {"choices": [{"message": {"content": json.dumps(report_data)}}]}
                ).encode()

        with patch("src.ai_analyzer.urlopen", return_value=FakeResponse()) as urlopen_mock:
            report = request_deka_report(
                api_key="test-key",
                base_url="https://dekallm.cloudeka.ai/v1/",
                model="test-model",
                archive_name="node.tar.gz",
                system_instruction="triage",
                user_payload="log evidence",
            )

        request = urlopen_mock.call_args.args[0]
        self.assertEqual(request.full_url, "https://dekallm.cloudeka.ai/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(report.severity, "HIGH")
        self.assertIsInstance(report, TriageReport)

    def test_analysis_sends_the_expected_triage_schema_to_the_model(self) -> None:
        report = TriageReport(
            archive_name="node.tar.gz",
            severity="INFO",
            primary_subsystem="HEALTHY_OR_INCONCLUSIVE",
            executive_summary="Tidak ada anomali yang terdeteksi.",
            root_cause_hypothesis="Data belum cukup untuk menentukan akar masalah.",
            affected_components=[],
            evidences=[],
            l1_verification_steps=["Kumpulkan log pada rentang waktu kejadian."],
            l2_escalation_notes="Lampirkan log lengkap jika masalah berulang.",
        )
        with (
            patch.dict("os.environ", {"DEKA_API_KEY": "test-key", "DEKA_MODEL": "test-model"}),
            patch("src.ai_analyzer.build_reference_context", return_value=""),
            patch("src.ai_analyzer.request_deka_report", return_value=report) as api_request,
        ):
            analyze_with_ai("node.tar.gz", 1, [], prompt_path=Path("missing-prompt.md"))

        system_instruction = api_request.call_args.kwargs["system_instruction"]
        schema_text = system_instruction.split(
            "<triage_json_schema>\n",
            1,
        )[1].split("\n</triage_json_schema>", 1)[0]
        schema = json.loads(schema_text)
        properties = schema["properties"]
        self.assertEqual(
            properties["severity"]["enum"],
            ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"],
        )
        self.assertEqual(
            properties["primary_subsystem"]["enum"],
            [
                "GPU_COMPUTE",
                "NVLINK_FABRIC",
                "GRACE_HOST_OS",
                "BMC_POWER_THERMAL",
                "HEALTHY_OR_INCONCLUSIVE",
            ],
        )
        self.assertIn("evidences", schema["required"])

    def test_analysis_uses_gemini_key_and_openai_compatible_endpoint(self) -> None:
        report = TriageReport(
            archive_name="node.tar.gz",
            severity="INFO",
            primary_subsystem="HEALTHY_OR_INCONCLUSIVE",
            executive_summary="Tidak ada anomali yang terdeteksi.",
            root_cause_hypothesis="Data belum cukup untuk menentukan akar masalah.",
            affected_components=[],
            evidences=[],
            l1_verification_steps=["Kumpulkan log pada rentang waktu kejadian."],
            l2_escalation_notes="Lampirkan log lengkap jika masalah berulang.",
        )
        with (
            patch.dict("os.environ", {"GEMINI_API_KEY": "gemini-test-key"}, clear=True),
            patch("src.ai_analyzer.build_reference_context", return_value=""),
            patch("src.ai_analyzer.request_deka_report", return_value=report) as api_request,
        ):
            analyze_with_ai("node.tar.gz", 1, [], prompt_path=Path("missing-prompt.md"))

        request = api_request.call_args.kwargs
        self.assertEqual(request["api_key"], "gemini-test-key")
        self.assertEqual(request["model"], "gemini-2.5-flash")
        self.assertEqual(
            request["base_url"],
            "https://generativelanguage.googleapis.com/v1beta/openai",
        )


if __name__ == "__main__":
    unittest.main()
