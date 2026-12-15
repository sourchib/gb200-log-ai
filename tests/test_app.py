"""Unit and integration tests for NVIDIA GB200 Log Collector, Generator & AI Triage."""

from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.log_generator import generate_live_gb200_logs
from app.log_parser import (
    extract_files_universally,
    parse_all_logs,
    redact_sensitive_text,
    sanitize_relative_path,
)
from app.models import DiagnosisResult, GenerateLogRequest, XidEvent
from app.storage import TriageStorage
from app.xid_catalog import XidCatalogEngine
from main import app


class TestXidCatalogAndParser(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = XidCatalogEngine()

    def test_catalog_loaded_from_xlsx_or_fallback(self) -> None:
        self.assertGreaterEqual(len(self.catalog.xids), 180)
        self.assertGreaterEqual(len(self.catalog.guidance), 40)
        self.assertGreaterEqual(len(self.catalog.decodes), 130)
        self.assertGreaterEqual(len(self.catalog.policies), 60)

    def test_xid_144_150_bitmask_decode(self) -> None:
        ev = XidEvent(
            code=149,
            subcode="NETIR_LINK_EVT",
            link=4,
            intr_info="0x00400011",
            error_status="0x00000000",
            reported_severity="Fatal",
        )
        dec = self.catalog.decode_144_150(ev)
        self.assertIsNotNone(dec)
        assert dec is not None
        self.assertEqual(dec.xid, 149)
        self.assertEqual(dec.in_operation_action, "XID_154_EVAL")
        self.assertEqual(dec.investigatory_action, "INVESTIGATE_LINK_SI")

    def test_policy_match_hbm_row_remap_pass(self) -> None:
        events = [
            XidEvent(code=48, raw_line="Xid (PCI:0000:08:00.0): 48, DBE"),
            XidEvent(code=63, raw_line="Xid (PCI:0000:08:00.0): 63, Row remap"),
            XidEvent(code=94, raw_line="Xid (PCI:0000:08:00.0): 94, Contained"),
        ]
        matches = self.catalog.match_parsing_policy(events)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].priority_order, 7)
        self.assertEqual(matches[0].in_operation_action, "WORKFLOW_ECC_CONTAINMENT")

    def test_redaction_preserves_vbios_and_bdf_but_masks_ip_mac(self) -> None:
        sample = (
            "Mgmt IP: 10.140.22.48 MAC: 0c:42:a1:8f:33:b2 "
            "VBIOS: 97.00.90.00.00 Driver: 575.51.03 PCI: 0000:08:00.0"
        )
        redacted, stats = redact_sensitive_text(sample, disable_redaction=False)
        self.assertIn("[REDACTED_IPv4]", redacted)
        self.assertIn("[REDACTED_MAC]", redacted)
        self.assertIn("97.00.90.00.00", redacted)
        self.assertIn("575.51.03", redacted)
        self.assertIn("0000:08:00.0", redacted)
        self.assertEqual(stats.ipv4_masked, 1)
        self.assertEqual(stats.mac_masked, 1)

        unredacted, stats_off = redact_sensitive_text(sample, disable_redaction=True)
        self.assertEqual(unredacted, sample)
        self.assertFalse(stats_off.redaction_enabled)

    def test_path_traversal_sanitization_and_universal_archive_extraction(self) -> None:
        self.assertIsNone(sanitize_relative_path("../../etc/passwd"))
        self.assertEqual(sanitize_relative_path("/var/log/onekeylog"), "var/log/onekeylog")

        # Build a zip containing a nested extensionless file and a traversal attempt
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("../../evil.txt", "should not escape")
            zf.writestr("dmesg_raw_noext", b"NVRM: Xid (PCI:0000:08:00.0): 79, GPU has fallen off the bus\n\xe9")

        # Build a tar.gz alongside
        tbuf = io.BytesIO()
        with tarfile.open(fileobj=tbuf, mode="w:gz") as tf:
            data = b"0x001 | 12/12/2026 | 09:00:00 | Temp | GPU0_Temp | Critical | Asserted\n"
            ti = tarfile.TarInfo(name="bmc_sel.csv")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))

        extracted = extract_files_universally([
            ("bundle.zip", zbuf.getvalue()),
            ("sel.tgz", tbuf.getvalue()),
        ])
        paths = [p for p, _ in extracted]
        self.assertTrue(any("dmesg_raw_noext" in p for p in paths))
        self.assertTrue(any("bmc_sel.csv" in p for p in paths))
        self.assertFalse(any("evil.txt" in p for p in paths))

        parsed = parse_all_logs([("bundle.zip", zbuf.getvalue())], disable_redaction=False)
        self.assertEqual(len(parsed["xid_events"]), 1)
        self.assertEqual(parsed["xid_events"][0].code, 79)


class TestFastAPIEndpoints(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_health_and_ui(self) -> None:
        r_ui = self.client.get("/")
        self.assertEqual(r_ui.status_code, 200)
        self.assertIn("NVIDIA GB200 Log Collector &amp; AI Triage", r_ui.text)

        r_health = self.client.get("/health")
        self.assertEqual(r_health.status_code, 200)
        body = r_health.json()
        self.assertEqual(body["status"], "ok")
        self.assertGreater(body["catalog_xids"], 100)

    def test_sample_triage_history_and_chatbot_fallback(self) -> None:
        r_sample = self.client.post(
            "/api/triage/sample",
            data={"rack_identity": "CGK3A-RACK04-TRAY02", "disable_redaction": "false"},
        )
        self.assertEqual(r_sample.status_code, 200)
        diag = r_sample.json()
        self.assertEqual(diag["overall_severity"], "HIGH")
        self.assertTrue(diag["redaction"]["redaction_enabled"])
        self.assertGreater(diag["redaction"]["ipv4_masked"], 0)
        self.assertGreater(len(diag["xid_144_150_decodes"]), 0)
        self.assertEqual(diag["policy_matches"][0]["sub_category"], "Link SI Disruption")
        self.assertGreater(len(diag["sop_steps"]), 2)

        # History persistence
        r_hist = self.client.get("/api/history")
        self.assertEqual(r_hist.status_code, 200)
        ids = [item["id"] for item in r_hist.json()]
        self.assertIn(diag["id"], ids)

        # Chatbot with diagnosis context
        r_chat = self.client.post(
            "/api/chat",
            json={
                "question": "Jelaskan XID 149 dan urutan SOP-nya",
                "diagnosis_id": diag["id"],
                "selected_excerpts": ["NVRM: Xid (PCI:0000:08:00.0): 149 NETIR_LINK_EVT"],
            },
        )
        self.assertEqual(r_chat.status_code, 200)
        chat = r_chat.json()
        self.assertIn(149, chat["referenced_xids"])
        self.assertIn("XID 149", chat["answer"])

        # Cleanup test history record
        r_del = self.client.delete(f"/api/history/{diag['id']}")
        self.assertEqual(r_del.status_code, 200)

    def test_upload_extensionless_and_generator_pipeline(self) -> None:
        gen = generate_live_gb200_logs(
            GenerateLogRequest(
                rack_identity="CGK3A-RACK09-TRAY01",
                scenario="hbm_ecc_row_remap",
            )
        )
        self.assertIn("dmesg_xid.log", gen.files)
        self.assertIn("bmc_ipmi_sel.log", gen.files)
        self.assertIn("sdr_sensors.out", gen.files)

        # Upload extensionless log file
        r_up = self.client.post(
            "/api/triage/analyze",
            files=[("files", ("raw_dmesg_no_ext", gen.files["dmesg_xid.log"].encode("utf-8"), "application/octet-stream"))],
            data={"rack_identity": "CGK3A-RACK09-TRAY01", "disable_redaction": "false"},
        )
        self.assertEqual(r_up.status_code, 200)
        res = r_up.json()
        self.assertEqual(res["policy_matches"][0]["sub_category"], "Row Remapping Pass")
        self.client.delete(f"/api/history/{res['id']}")

    def test_large_nvidia_bug_report_preserves_middle_xids(self) -> None:
        padding = ("2026-12-12T10:00:00Z host info: normal telemetry line\n" * 9000)
        huge_log = (
            padding
            + "2026-12-12T10:01:00Z host kernel: NVRM: Xid (PCI:0000:08:00.0): 48, DBE\n"
            + "2026-12-12T10:01:01Z host kernel: NVRM: Xid (PCI:0000:08:00.0): 63, Row remap\n"
            + "2026-12-12T10:01:02Z host kernel: NVRM: Xid (PCI:0000:08:00.0): 94, Contained\n"
            + padding
        ).encode("utf-8")
        r_up = self.client.post(
            "/api/triage/analyze",
            files=[("files", ("nvidia-bug-report.log", huge_log, "text/plain"))],
            data={"rack_identity": "CGK3A-RACK04-TRAY02", "disable_redaction": "false"},
        )
        self.assertEqual(r_up.status_code, 200)
        res = r_up.json()
        xid_codes = {e["code"] for e in res["xid_events"]}
        self.assertTrue({48, 63, 94}.issubset(xid_codes))
        self.assertEqual(res["policy_matches"][0]["sub_category"], "Row Remapping Pass")
        self.client.delete(f"/api/history/{res['id']}")

    def test_ai_config_override_and_clear(self) -> None:
        r1 = self.client.post(
            "/api/config/ai",
            json={"api_key": "test-dummy-key-123456", "model": "gemini-3.5-flash-lite"},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.json()["configured"])
        self.assertEqual(r1.json()["source"], "ui_config")

        r2 = self.client.post("/api/config/ai", json={"clear_override": True})
        self.assertEqual(r2.status_code, 200)
        self.assertNotEqual(r2.json()["source"], "ui_config")

    def test_qwen_provider_config_override(self) -> None:
        r_q = self.client.post(
            "/api/config/ai",
            json={
                "provider": "qwen_api",
                "qwen_api_key": "sk-test-qwen-123456",
                "qwen_base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                "qwen_model": "qwen3-coder-plus",
            },
        )
        self.assertEqual(r_q.status_code, 200)
        body = r_q.json()
        self.assertEqual(body["provider"], "qwen_api")
        self.assertTrue(body["qwen_configured"])
        self.assertEqual(body["qwen_model"], "qwen3-coder-plus")
        self.assertIn("qwen_cli", body["available_providers"])
        self.client.post("/api/config/ai", json={"clear_override": True})

    def test_generator_download_and_storage_clear_all(self) -> None:
        r_dl = self.client.post(
            "/api/generator/download",
            json={"rack_identity": "CGK3A-RACK04-TRAY02", "scenario": "nvlink5_si_disruption"},
        )
        self.assertEqual(r_dl.status_code, 200)
        self.assertEqual(r_dl.headers["content-type"], "application/gzip")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_store = TriageStorage(data_dir=Path(tmpdir))
            d1 = DiagnosisResult(
                id="diag-test-1",
                created_at="2026-12-12T10:00:00Z",
                rack_identity="RACK-01",
                overall_severity="HIGH",
                executive_summary="**Summary** test",
                root_cause_diagnosis="Root cause test",
            )
            tmp_store.save_diagnosis(d1)
            items = tmp_store.list_history()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].executive_summary_short, "Summary test")
            self.assertEqual(tmp_store.clear_all_diagnoses(), 1)
            self.assertEqual(len(tmp_store.list_history()), 0)

    def test_live_generator_uses_local_today_date_and_filter_date_works(self) -> None:
        local_now = datetime.now().astimezone()
        today_iso = local_now.strftime("%Y-%m-%d")
        today_ipmi = local_now.strftime("%m/%d/%Y")
        yesterday_iso = (local_now - timedelta(days=1)).strftime("%Y-%m-%d")

        gen = generate_live_gb200_logs(
            GenerateLogRequest(
                rack_identity="CGK3A-RACK04-TRAY02",
                scenario="nvlink5_si_disruption",
            )
        )
        self.assertTrue(gen.generated_at.startswith(today_iso))
        self.assertIn(today_iso, gen.files["dmesg_xid.log"])
        self.assertIn(today_ipmi, gen.files["bmc_ipmi_sel.log"])

        mixed_log = (
            f"{yesterday_iso}T08:00:00+07:00 node01 kernel: NVRM: Xid (PCI:0000:08:00.0): 79, Old day fault\n"
            f"{today_iso}T10:00:00+07:00 node01 kernel: NVRM: Xid (PCI:0000:08:00.0): 48, Today DBE\n"
            "GPU0_Core_Temp | 74.0 degrees C | ok\n"
        ).encode("utf-8")

        r_up = self.client.post(
            "/api/triage/analyze",
            files=[("files", ("mixed_dmesg.log", mixed_log, "text/plain"))],
            data={
                "rack_identity": "CGK3A-RACK04-TRAY02",
                "disable_redaction": "false",
                "filter_date": "today",
            },
        )
        self.assertEqual(r_up.status_code, 200)
        res = r_up.json()
        self.assertEqual(res["filter_date"], today_iso)
        codes = [e["code"] for e in res["xid_events"]]
        self.assertEqual(codes, [48])
        self.assertEqual(len(res["sdr_readings"]), 1)
        self.client.delete(f"/api/history/{res['id']}")

    def test_kaytus_server_sample_generator_and_dashboard(self) -> None:
        r_scen = self.client.get("/api/generator/scenarios?platform=kaytus")
        self.assertEqual(r_scen.status_code, 200)
        self.assertIn("kaytus_onekeylog_psu_thermal", r_scen.json())

        r_samp = self.client.post(
            "/api/triage/sample",
            data={"rack_identity": "KAYTUS-NF5468-NODE01", "platform": "kaytus"},
        )
        self.assertEqual(r_samp.status_code, 200)
        diag = r_samp.json()
        self.assertEqual(diag["rack_identity"], "KAYTUS-NF5468-NODE01")
        self.assertIn("ONEKEYLOG", diag["categories"])
        self.assertTrue(any(e["code"] == 79 for e in diag["xid_events"]))
        self.assertTrue(any("[KAYTUS " in s["title"] for s in diag["sop_steps"]))
        self.assertTrue(any("KAYTUS SNMP Trap Library V1.0" in s["source_rule"] for s in diag["sop_steps"]))

        r_kcat = self.client.get("/api/catalog/kaytus")
        self.assertEqual(r_kcat.status_code, 200)
        kcat = r_kcat.json()
        self.assertEqual(kcat["enterprise_oid"], "1.3.6.1.4.1.37945")
        self.assertGreaterEqual(len(kcat["trap_alerts"]), 5)

        r_dash = self.client.get("/api/dashboard/summary")
        self.assertEqual(r_dash.status_code, 200)
        dash = r_dash.json()
        self.assertGreaterEqual(dash["platform_counts"]["kaytus"], 1)

        self.client.delete(f"/api/history/{diag['id']}")


if __name__ == "__main__":
    unittest.main()
