from __future__ import annotations

import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXTENSIONS = {
    ".log", ".txt", ".out", ".err", ".json", ".yaml", ".yml", ".conf", ".cfg", ".csv"
}

ALLOWED_FILENAMES = {
    "dmesg", "syslog", "messages", "kern.log", "auth.log", "boot.log",
    "nvidia-smi", "nvidia-bug-report.log", "ipmitool", "sel", "sdr", "bmc"
}

MAX_TOTAL_EXTRACT_BYTES = 500 * 1024 * 1024
MAX_SINGLE_FILE_BYTES = 25 * 1024 * 1024


@dataclass
class ExtractedLogFile:
    relative_path: str
    full_path: Path
    size_bytes: int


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
    if any(base in name_lower for base in ("syslog", "dmesg", "messages", "nvidia", "nvlink", "bmc", "ipmi", "thermal", "xid")):
        if suffix_lower not in {".gz", ".xz", ".bz2", ".zip", ".bin", ".img", ".core", ".so"}:
            return True
    return False


def extract_archive(archive_path: Path, extract_root: Path) -> list[ExtractedLogFile]:
    if extract_root.exists():
        shutil.rmtree(extract_root)
    extract_root.mkdir(parents=True, exist_ok=True)

    extracted_files: list[ExtractedLogFile] = []
    total_extracted = 0

    with tarfile.open(archive_path, mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            if not is_relevant_log(member.name, member.size):
                continue
            if total_extracted + member.size > MAX_TOTAL_EXTRACT_BYTES:
                break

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

    return extracted_files
