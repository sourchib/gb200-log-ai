from __future__ import annotations

import re
import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ALLOWED_EXTENSIONS = {
    ".log", ".txt", ".out", ".err", ".json", ".yaml", ".yml", ".conf", ".cfg", ".csv",
    ".sdr", ".sdl",
}

ALLOWED_FILENAMES = {
    "dmesg", "syslog", "messages", "kern.log", "auth.log", "boot.log",
    "nvidia-smi", "nvidia-bug-report.log", "ipmitool", "sel", "sdr", "bmc"
}

MAX_TOTAL_EXTRACT_BYTES = 500 * 1024 * 1024
MAX_SINGLE_FILE_BYTES = 25 * 1024 * 1024

DIAGNOSTIC_ARTIFACTS = {
    "HMC": re.compile(
        r"(?<![a-z0-9])hmc(?![a-z0-9])|hardware[\s._-]*management[\s._-]*controller",
        re.IGNORECASE,
    ),
    "SDR": re.compile(r"(?<![a-z0-9])sdr(?![a-z0-9])|sensor[\s._-]*data[\s._-]*record", re.IGNORECASE),
    "SDL": re.compile(r"(?<![a-z0-9])sdl(?![a-z0-9])", re.IGNORECASE),
    "SEL": re.compile(r"(?<![a-z0-9])sel(?![a-z0-9])|system[\s._-]*event[\s._-]*log", re.IGNORECASE),
}


@dataclass
class ExtractedLogFile:
    relative_path: str
    full_path: Path
    size_bytes: int


@dataclass
class ArchiveExtraction:
    log_files: list[ExtractedLogFile]
    diagnostic_artifacts: dict[str, list[str]]


def is_relevant_log(member_name: str, size: int) -> bool:
    if size <= 0 or size > MAX_SINGLE_FILE_BYTES:
        return False
    p = Path(member_name)
    name_lower = p.name.lower()
    suffix_lower = p.suffix.lower()

    if name_lower in ALLOWED_FILENAMES:
        return True
    if suffix_lower in ALLOWED_EXTENSIONS:
        return True
    if any(
        base in name_lower
        for base in (
            "syslog", "dmesg", "messages", "nvidia", "nvlink", "bmc", "ipmi",
            "hmc", "sdr", "sdl", "thermal", "xid",
        )
    ):
        if suffix_lower not in {".gz", ".xz", ".bz2", ".zip", ".bin", ".img", ".core", ".so"}:
            return True
    return False


def extract_archive(archive_path: Path, extract_root: Path) -> ArchiveExtraction:
    if extract_root.exists():
        shutil.rmtree(extract_root)
    extract_root.mkdir(parents=True, exist_ok=True)

    extracted_files: list[ExtractedLogFile] = []
    diagnostic_artifacts = {artifact: [] for artifact in DIAGNOSTIC_ARTIFACTS}
    total_extracted = 0
    extraction_limit_reached = False

    with tarfile.open(archive_path, mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            member_basename = PurePosixPath(member.name).name
            for artifact, pattern in DIAGNOSTIC_ARTIFACTS.items():
                if pattern.search(member_basename):
                    diagnostic_artifacts[artifact].append(member.name)

            if extraction_limit_reached:
                continue
            if not is_relevant_log(member.name, member.size):
                continue
            if total_extracted + member.size > MAX_TOTAL_EXTRACT_BYTES:
                extraction_limit_reached = True
                continue

            tf.extract(member, path=extract_root, filter="data")
            out_file = (extract_root / member.name).resolve()
            if out_file.is_file():
                total_extracted += member.size
                extracted_files.append(
                    ExtractedLogFile(
                        relative_path=member.name,
                        full_path=out_file,
                        size_bytes=member.size,
                    )
                )

    return ArchiveExtraction(
        log_files=extracted_files,
        diagnostic_artifacts=diagnostic_artifacts,
    )
