from __future__ import annotations

import io
import sqlite3
import tarfile
import tempfile
import unittest
from pathlib import Path

from src import database
from src.extractor import extract_archive
from src.prefilter import extract_anomaly_snippets


class ExtractArchiveTests(unittest.TestCase):
    def test_detects_diagnostic_artifacts_even_when_files_are_not_extracted(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive_path = root / "diagnostics.tar.gz"
            files = {
                "bmc/IPMI_SDR_dump.bin": b"not an extracted log",
                "bmc/ipmi_sdl.txt": b"SDL data",
                "bmc/system-event-log.txt": b"SEL data",
                "bmc/HMC_event.log": b"HMC event data",
                "bmc/sensor_dump.sdr": b"Sensor data record",
            }
            with tarfile.open(archive_path, "w:gz") as archive:
                for name, content in files.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(content)
                    archive.addfile(info, io.BytesIO(content))

            result = extract_archive(archive_path, root / "extracted")
            snippets = extract_anomaly_snippets(result.log_files)

        self.assertEqual(
            result.diagnostic_artifacts["SDR"],
            ["bmc/IPMI_SDR_dump.bin", "bmc/sensor_dump.sdr"],
        )
        self.assertEqual(result.diagnostic_artifacts["SDL"], ["bmc/ipmi_sdl.txt"])
        self.assertEqual(result.diagnostic_artifacts["SEL"], ["bmc/system-event-log.txt"])
        self.assertEqual(result.diagnostic_artifacts["HMC"], ["bmc/HMC_event.log"])
        self.assertEqual(
            {log.relative_path for log in result.log_files},
            {
                "bmc/ipmi_sdl.txt",
                "bmc/system-event-log.txt",
                "bmc/HMC_event.log",
                "bmc/sensor_dump.sdr",
            },
        )
        self.assertTrue(
            any("HMC telemetry context" in snippet.matched_signals for snippet in snippets)
        )
        self.assertTrue(
            any("SEL telemetry context" in snippet.matched_signals for snippet in snippets)
        )

    def test_does_not_match_artifact_acronyms_inside_other_words(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive_path = root / "diagnostics.tar.gz"
            content = b"unrelated"
            with tarfile.open(archive_path, "w:gz") as archive:
                info = tarfile.TarInfo("logs/sdrm_sdlm_selm.txt")
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))

            result = extract_archive(archive_path, root / "extracted")

        self.assertEqual(result.diagnostic_artifacts, {"HMC": [], "SDR": [], "SDL": [], "SEL": []})


class DiagnosisDatabaseTests(unittest.TestCase):
    def test_migrates_existing_database_and_round_trips_artifact_paths(self) -> None:
        original_db_path = database.DB_PATH
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                database.DB_PATH = Path(temp_dir) / "legacy.db"
                with sqlite3.connect(database.DB_PATH) as conn:
                    conn.executescript(
                        """
                        CREATE TABLE diagnoses (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            archive_name TEXT NOT NULL,
                            rack_node TEXT DEFAULT '',
                            severity TEXT NOT NULL,
                            primary_subsystem TEXT NOT NULL,
                            executive_summary TEXT NOT NULL,
                            root_cause_hypothesis TEXT NOT NULL,
                            affected_components_json TEXT NOT NULL,
                            evidences_json TEXT NOT NULL,
                            l1_steps_json TEXT NOT NULL,
                            l2_notes TEXT NOT NULL,
                            created_at TEXT NOT NULL
                        );
                        """
                    )

                report = {
                    "archive_name": "diagnostics.tar.gz",
                    "diagnostic_artifacts": {"SDR": ["bmc/sdr.txt"]},
                    "severity": "INFO",
                    "primary_subsystem": "HEALTHY_OR_INCONCLUSIVE",
                    "executive_summary": "No anomaly found.",
                    "root_cause_hypothesis": "N/A",
                    "affected_components": [],
                    "evidences": [],
                    "l1_verification_steps": [],
                    "l2_escalation_notes": "",
                }
                diagnosis_id = database.save_diagnosis(report)

                self.assertEqual(
                    database.get_diagnosis(diagnosis_id)["diagnostic_artifacts"],
                    {"SDR": ["bmc/sdr.txt"]},
                )
                self.assertEqual(
                    database.list_diagnoses()[0]["diagnostic_artifacts"],
                    {"SDR": ["bmc/sdr.txt"]},
                )
        finally:
            database.DB_PATH = original_db_path


if __name__ == "__main__":
    unittest.main()
