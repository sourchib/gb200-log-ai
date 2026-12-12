"""Universal log collector, safe archive extractor, IP/MAC redactor, and GB200 parser."""

from __future__ import annotations

import bz2
import gzip
import io
import lzma
import re
import tarfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple

from app.config import logger, settings
from app.models import (
    ParsedFileInfo,
    RedactionStats,
    SdrReading,
    SelEvent,
    SeverityLevel,
    XidEvent,
)

# Regexes carefully crafted to avoid corrupting VBIOS versions (e.g. 97.00.90.00.00),
# 3-part driver versions (575.51.03), or PCI BDFs (0000:08:00.0).
IPV4_RE = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"
)
IPV6_RE = re.compile(
    r"(?<![0-9A-Fa-f:])"
    r"(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{1,4}"
    r"(?![0-9A-Fa-f:.])"
    r"|(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){1,5}:(?:[0-9A-Fa-f]{1,4}:?){1,4}(?![0-9A-Fa-f:.])"
)
MAC_RE = re.compile(
    r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"
)

# XID regexes
XID_NVLINK5_RE = re.compile(
    r"(?:(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?|\w{3}\s+\d+\s+\d{2}:\d{2}:\d{2})\s+.*?)?"
    r"(?:NVRM:\s*)?(?P<type>S?Xid)\s*\((?:PCI:)?(?P<bdf>[0-9a-fA-F:\.]+)\)\s*:\s*"
    r"(?P<code>\d+)"
    r"(?:\s*,?\s*(?:pid=\S+,?\s*(?:name=[^,]+,?\s*)?)?)?"
    r"(?P<body1>[^()\n]*?)"
    r"\((?P<regs>(?:0x[0-9a-fA-F]+\s*)+)\)"
    r"(?P<tail>[^\n]*)",
    re.IGNORECASE,
)

XID_STD_RE = re.compile(
    r"(?:(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?|\w{3}\s+\d+\s+\d{2}:\d{2}:\d{2})\s+.*?)?"
    r"(?:NVRM:\s*|nvidia-nvswitch:\s*)?(?P<type>S?Xid)\s*\((?:PCI:)?(?P<bdf>[0-9a-fA-F:\.]+)\)\s*[:,\s]\s*"
    r"(?P<code>\d+)\s*(?:,|\s|$)(?P<msg>[^\n]*)",
    re.IGNORECASE,
)

XID_GENERIC_RE = re.compile(
    r"\b(?P<type>S?XID)\s*(?:code\s*[:=]?\s*|#\s*|:\s*|\s+)(?P<code>\d{1,5})\b(?P<msg>[^\n]*)",
    re.IGNORECASE,
)

XID_154_RE = re.compile(
    r"GPU recovery action changed from\s+[^\s(]+\s*\([^)]+\)\s+to\s+0x[0-9a-fA-F]+\s*\((?P<action>[^)]+)\)",
    re.IGNORECASE,
)

LINK_RE = re.compile(r"\blink\s*(?:=|:)?\s*(?P<link>-?\d+)\b", re.IGNORECASE)
SUBCODE_RE = re.compile(
    r"\b(SAW_MVB|RLW_CTRL|RLW_REMAP|RLW_RSPCOL|RLW_RXPIPE|RLW_SRC_TRACK|"
    r"RLW_TAGSTATE|TLW_CTRL|TLW_RX_PIPE[01]|TLW_RX|TLW_TX_PIPE[01]|TLW_TX|"
    r"TREX|NVLPW_CTRL|NVLPW|NETIR_LINK_EVT|NETIR_LINK_DOWN|NETIR_BER_EVENT|"
    r"NETIR_MFDE_EVENT|NETIR_INT|NETIR|MSE_WATCHDOG|MSE\s+Degraded)\b",
    re.IGNORECASE,
)
REP_SEV_RE = re.compile(r"\b(Non-?fatal|Fatal|Link-?Fatal)\b", re.IGNORECASE)

# IPMI SEL pipe/tabular/text patterns
SEL_PIPE_RE = re.compile(
    r"^\s*(?P<id>[0-9a-fA-Fx]+)\s*\|\s*"
    r"(?P<date>[\d/\-]+)\s*\|\s*"
    r"(?P<time>[\d:]+(?:\.\d+)?)\s*\|\s*"
    r"(?P<sensor>[^|]+)\|\s*"
    r"(?P<desc>.+?)(?:\s*\|\s*(?P<status>[^|\n]+))?\s*$"
)
SEL_LINE_RE = re.compile(
    r"(?:\bSEL\b|\bIPMI\b|\bBMC\b).*?"
    r"(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?)?.*?"
    r"(?P<sev>CRITICAL|FATAL|ERROR|WARNING|ASSERTED|DEGRADED|FAULT)",
    re.IGNORECASE,
)

# IPMI SDR patterns
SDR_PIPE_RE = re.compile(
    r"^\s*(?P<name>[^|\n]{2,55}?)\s*\|\s*"
    r"(?P<reading>[-+]?\d+(?:\.\d+)?)\s*(?P<unit>degrees\s*C|C|F|Watts|W|RPM|Volts|V|Amps|A|LPM|%|kPa)?\s*\|\s*"
    r"(?P<status>ok|nc|cr|nr|lnc|lcr|lnr|unc|ucr|unr|ns|warning|critical|fault)\b(?P<extra>[^\n]*)",
    re.IGNORECASE,
)

PATTERNS_BUG_RE = re.compile(
    r"(Driver Version|CUDA Version|VBIOS Version|Product Name|GPU Recovery Action|"
    r"Row Remapping|Pending\s*:\s*Yes|Uncorrectable|SRAM Threshold|PCIe.*Link|"
    r"NVLink.*Inactive|Fabric State)",
    re.IGNORECASE,
)
PATTERNS_ONEKEY_RE = re.compile(
    r"(BMC Firmware|SBIOS|NVSwitch|CDU|Leak|Manifold|PSU|VRD|C2C|Tray Serial|"
    r"Chassis|CRITICAL|FAULT|ERROR)",
    re.IGNORECASE,
)
SNIPPET_PRIORITY_RE = re.compile(
    r"(xid|critical|fatal|error|fault|cr\b|unc\b|recovery|remapping|"
    r"nvlink|netir|rlw_|tlw_|saw_mvb|pcie|aer|coolant|throttl)",
    re.IGNORECASE,
)
HIGH_VALUE_MEMBER_RE = re.compile(
    r"(xid|dmesg|syslog|messages|kern|journalctl|nvidia|bug-report|onekey|nvdebug|"
    r"execution_summary|sel|sdr|ipmi|redfish|bmc|nvlink|pcie|ecc|ras|health|log|txt|out|csv|json)",
    re.IGNORECASE,
)
SKIP_BINARY_EXTS = (
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp",
    ".pdf", ".so", ".dll", ".exe", ".bin", ".img", ".iso",
    ".pyc", ".pyo", ".o", ".a", ".lib", ".whl", ".woff", ".woff2",
    ".ttf", ".mp4", ".avi", ".mov", ".db", ".sqlite",
)


def _should_skip_member(rel_path: str) -> bool:
    lower = rel_path.lower()
    if lower.endswith(SKIP_BINARY_EXTS):
        return True
    # NVDebug bundles include duplicate HTML mirrors of raw logs under reports/
    if "/reports/" in f"/{lower}" and lower.endswith(".html"):
        return True
    return False


def sanitize_relative_path(raw_name: str) -> Optional[str]:
    """Normalize archive member path and block path traversal."""
    if not raw_name:
        return None
    cleaned = raw_name.replace("\\", "/").strip()
    if "\x00" in cleaned:
        return None
    parts = [p for p in PurePosixPath(cleaned).parts if p not in ("", "/", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def redact_sensitive_text(text: str, disable_redaction: bool) -> Tuple[str, RedactionStats]:
    stats = RedactionStats(redaction_enabled=not disable_redaction)
    if disable_redaction or not text:
        return text, stats

    def _sub_v4(match: re.Match) -> str:
        ip = match.group(0)
        if ip in ("127.0.0.1", "0.0.0.0"):
            return ip
        stats.ipv4_masked += 1
        return "[REDACTED_IPv4]"

    def _sub_v6(match: re.Match) -> str:
        val = match.group(0)
        # Skip short kernel/PCI timestamps like 08:00:00 if pure digits with 2 colons
        if re.match(r"^\d{2}:\d{2}:\d{2}$", val):
            return val
        stats.ipv6_masked += 1
        return "[REDACTED_IPv6]"

    def _sub_mac(match: re.Match) -> str:
        stats.mac_masked += 1
        return "[REDACTED_MAC]"

    text = MAC_RE.sub(_sub_mac, text)
    text = IPV4_RE.sub(_sub_v4, text)
    text = IPV6_RE.sub(_sub_v6, text)
    return text, stats


def _is_likely_binary(raw: bytes) -> bool:
    if not raw:
        return False
    sample = raw[:8192]
    if b"\x00" in sample:
        return True
    non_text = sum(
        1 for b in sample if b < 9 or (13 < b < 32) or b == 127
    )
    return (non_text / len(sample)) > 0.25


def _decode_bytes(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _compact_large_text(text: str, max_chars: int) -> str:
    """Keep head, tail, and all fault/XID/SEL/SDR lines when a log file exceeds max_chars."""
    if len(text) <= max_chars:
        return text

    head_budget = min(40_000, max_chars // 5)
    tail_budget = min(60_000, max_chars // 4)
    mid_budget = max_chars - head_budget - tail_budget

    head = text[:head_budget]
    tail = text[-tail_budget:]
    middle = text[head_budget:-tail_budget]

    kept_lines: List[str] = []
    used = 0
    for ln in middle.splitlines():
        if SNIPPET_PRIORITY_RE.search(ln) or "|" in ln:
            ln_len = len(ln) + 1
            if used + ln_len > mid_budget:
                break
            kept_lines.append(ln)
            used += ln_len

    mid_block = "\n".join(kept_lines)
    return (
        f"{head}\n"
        f"... [COMPACTED LARGE LOG: {len(text)} chars -> preserved relevant fault/XID/SEL/SDR lines] ...\n"
        f"{mid_block}\n"
        f"... [TAIL] ...\n"
        f"{tail}"
    )


class ExtractionGuard:
    """Tracks extracted file count and byte budget to mitigate zip bombs."""

    def __init__(self) -> None:
        self.total_bytes = 0
        self.total_files = 0
        self.limit_reached = False

    def can_accept(self, size: int) -> bool:
        if self.total_files >= settings.max_extracted_files:
            self.limit_reached = True
            return False
        if size > 0 and (self.total_bytes + size) > settings.max_extracted_bytes and self.total_files > 0:
            self.limit_reached = True
            return False
        return True

    def consume(self, size: int) -> None:
        self.total_files += 1
        self.total_bytes += max(0, size)


def _detect_archive_kind(filename: str, raw: bytes) -> str:
    lower = filename.lower()
    if lower.endswith((".tar.gz", ".tgz")):
        return "tar.gz"
    if lower.endswith((".tar.bz2", ".tbz2")):
        return "tar.bz2"
    if lower.endswith((".tar.xz", ".txz")):
        return "tar.xz"
    if lower.endswith(".tar"):
        return "tar"
    if lower.endswith(".zip"):
        return "zip"
    if lower.endswith(".gz"):
        return "gz"
    if lower.endswith(".bz2"):
        return "bz2"
    if lower.endswith(".xz"):
        return "xz"

    # Magic bytes fallback for extensionless/misnamed files
    if raw.startswith(b"PK\x03\x04"):
        return "zip"
    if raw.startswith(b"\x1f\x8b"):
        return "gz"
    if raw.startswith(b"BZh"):
        return "bz2"
    if raw.startswith(b"\xfd7zXZ\x00"):
        return "xz"
    if len(raw) > 265 and raw[257:262] == b"ustar":
        return "tar"
    return "plain"


def extract_files_universally(
    inputs: List[Tuple[str, bytes]],
) -> List[Tuple[str, str]]:
    """
    Universally extract archives & read any text/log/extensionless files safely.
    Returns list of (relative_path, decoded_text).
    """
    guard = ExtractionGuard()
    results: List[Tuple[str, str]] = []

    def _process(rel_path: str, raw: bytes, depth: int) -> None:
        safe_path = sanitize_relative_path(rel_path) or "uploaded_log"
        lower_path = safe_path.lower()
        if lower_path.endswith(SKIP_BINARY_EXTS):
            return

        kind = _detect_archive_kind(safe_path, raw)

        if kind != "plain" and depth < settings.max_archive_depth:
            if kind in ("tar.gz", "tar.bz2", "tar.xz", "tar"):
                mode_map = {
                    "tar.gz": "r:gz",
                    "tar.bz2": "r:bz2",
                    "tar.xz": "r:xz",
                    "tar": "r:",
                }
                try:
                    with tarfile.open(
                        fileobj=io.BytesIO(raw), mode=mode_map[kind]
                    ) as tf:
                        members = [
                            m for m in tf.getmembers()
                            if m.isfile() and not (m.issym() or m.islnk())
                        ]
                        members.sort(
                            key=lambda m: (0 if HIGH_VALUE_MEMBER_RE.search(m.name) else 1, m.size)
                        )
                        for member in members:
                            sub_safe = sanitize_relative_path(member.name)
                            if not sub_safe or _should_skip_member(sub_safe):
                                continue
                            if not guard.can_accept(member.size):
                                break
                            fobj = tf.extractfile(member)
                            if fobj is None:
                                continue
                            sub_raw = fobj.read(min(member.size, 64 * 1024 * 1024) + 1)
                            if len(sub_raw) > 64 * 1024 * 1024:
                                sub_raw = sub_raw[: 64 * 1024 * 1024]
                            _process(f"{safe_path}/{sub_safe}", sub_raw, depth + 1)
                    return
                except tarfile.TarError:
                    pass  # Fall through to single-file decompression or plain read

            if kind == "zip":
                try:
                    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                        infos = [i for i in zf.infolist() if not i.is_dir()]
                        infos.sort(
                            key=lambda i: (0 if HIGH_VALUE_MEMBER_RE.search(i.filename) else 1, i.file_size)
                        )
                        for info in infos:
                            sub_safe = sanitize_relative_path(info.filename)
                            if not sub_safe or _should_skip_member(sub_safe):
                                continue
                            if not guard.can_accept(info.file_size):
                                break
                            with zf.open(info, "r") as zmember:
                                sub_raw = zmember.read(64 * 1024 * 1024)
                            _process(f"{safe_path}/{sub_safe}", sub_raw, depth + 1)
                    return
                except zipfile.BadZipFile:
                    pass

            if kind in ("gz", "bz2", "xz"):
                try:
                    if kind == "gz":
                        decomp = gzip.decompress(raw)
                    elif kind == "bz2":
                        decomp = bz2.decompress(raw)
                    else:
                        decomp = lzma.decompress(raw)
                    stem = re.sub(r"\.(gz|bz2|xz)$", "", safe_path, flags=re.IGNORECASE)
                    if stem == safe_path:
                        stem = f"{safe_path}_extracted"
                    _process(stem, decomp, depth + 1)
                    return
                except Exception:
                    pass

        if not guard.can_accept(len(raw)):
            return
        guard.consume(len(raw))
        if _is_likely_binary(raw):
            return

        text = _decode_bytes(raw)
        text = _compact_large_text(text, settings.max_text_chars_per_file)
        results.append((safe_path, text))

    for fname, blob in inputs:
        _process(fname, blob, 0)

    return results


def collect_from_local_paths(raw_paths: List[str]) -> List[Tuple[str, bytes]]:
    """Safely collect log files or directories from approved local roots."""
    if not settings.allow_local_collector:
        raise PermissionError("Pengambilan path lokal dinonaktifkan oleh konfigurasi server.")

    roots = settings.local_collector_roots
    collected: List[Tuple[str, bytes]] = []
    total_size = 0

    for item in raw_paths:
        p_str = item.strip()
        if not p_str:
            continue
        candidate = Path(p_str).expanduser().resolve()
        if not any(
            candidate == r or r in candidate.parents
            for r in roots
        ):
            raise PermissionError(
                f"Path '{p_str}' berada di luar direktori yang diizinkan "
                f"({', '.join(str(r) for r in roots)})."
            )
        if not candidate.exists():
            raise FileNotFoundError(f"Path lokal tidak ditemukan: {p_str}")

        targets = (
            [candidate]
            if candidate.is_file()
            else [f for f in sorted(candidate.rglob("*")) if f.is_file()]
        )
        for fp in targets[: settings.max_extracted_files]:
            resolved_fp = fp.resolve()
            if not any(resolved_fp == r or r in resolved_fp.parents for r in roots):
                continue
            size = resolved_fp.stat().st_size
            total_size += size
            if total_size > settings.max_upload_bytes:
                raise ValueError("Total ukuran file lokal melebihi batas upload.")
            rel_name = resolved_fp.name if candidate.is_file() else str(resolved_fp.relative_to(candidate.parent))
            collected.append((rel_name, resolved_fp.read_bytes()))

    return collected


def classify_file_and_categories(filename: str, content: str) -> Tuple[str, List[str]]:
    lower_name = filename.lower()
    lower_body = content[:12000].lower()
    categories: List[str] = []

    detected_type = "GENERIC_LOG"
    if "onekeylog" in lower_name or "onekey" in lower_body or "chassis_health" in lower_body:
        detected_type = "ONEKEYLOG"
        categories.append("ONEKEYLOG")
    if (
        "nvidia-bug-report" in lower_name
        or "nvdebug" in lower_name
        or "host_h11_nvidia_bug_report" in lower_name
        or "host_h5_node_nvidia_smi" in lower_name
        or "nvidia-smi" in lower_body
        or "nvidia bug report" in lower_body
        or "gpu recovery action" in lower_body
    ):
        if detected_type == "GENERIC_LOG":
            detected_type = "NVIDIA_BUG"
        categories.append("NVIDIA_BUG")
    if "sel" in lower_name or "ipmi sel" in lower_body or SEL_PIPE_RE.search(content):
        if detected_type == "GENERIC_LOG":
            detected_type = "BMC_SEL"
        categories.append("BMC_SEL")
    if "sdr" in lower_name or "coolant" in lower_body or SDR_PIPE_RE.search(content):
        if detected_type == "GENERIC_LOG":
            detected_type = "THERMAL_SDR"
        categories.append("THERMAL_SDR")

    if re.search(r"\bS?Xid\b", content, re.IGNORECASE):
        categories.append("NVIDIA_XID")
    if re.search(
        r"\b(nvlink|netir|rlw_|tlw_|saw_mvb|nvswitch|c2c|fabric)\b",
        content,
        re.IGNORECASE,
    ):
        categories.append("NVLINK_FABRIC")
    if re.search(
        r"\b(pcie|aer|fallen off the bus|pci express|flr|root port|bad_tlp|bad_dllp)\b",
        content,
        re.IGNORECASE,
    ):
        categories.append("PCIE")

    # Preserve order & uniqueness
    unique_cats = list(dict.fromkeys(categories))
    if not unique_cats:
        unique_cats = ["NVIDIA_XID" if "xid" in lower_body else "ONEKEYLOG"]
    return detected_type, unique_cats


def parse_xid_events(filename: str, content: str) -> List[XidEvent]:
    events: List[XidEvent] = []
    for line in content.splitlines():
        if "xid" not in line.lower():
            continue

        m5 = XID_NVLINK5_RE.search(line)
        if m5:
            code = int(m5.group("code"))
            regs = [r.strip() for r in m5.group("regs").split() if r.strip()]
            body = f"{m5.group('body1')} {m5.group('tail')}".strip()
            sub_m = SUBCODE_RE.search(body)
            link_m = LINK_RE.search(body)
            sev_m = REP_SEV_RE.search(body)
            events.append(
                XidEvent(
                    xid_type=m5.group("type").upper(),
                    code=code,
                    pci_bdf=m5.group("bdf"),
                    timestamp=(m5.group("ts") or "").strip(),
                    subcode=sub_m.group(1).upper() if sub_m else "",
                    reported_severity=sev_m.group(1) if sev_m else "",
                    link=int(link_m.group("link")) if link_m else None,
                    intr_info=regs[0] if len(regs) >= 1 else "",
                    error_status=regs[1] if len(regs) >= 2 else "",
                    debug_data=regs[2:],
                    context=body,
                    source_file=filename,
                    raw_line=line.strip(),
                )
            )
            continue

        ms = XID_STD_RE.search(line)
        if ms:
            code = int(ms.group("code"))
            msg = (ms.group("msg") or "").strip()
            sub_m = SUBCODE_RE.search(msg)
            link_m = LINK_RE.search(msg)
            sev_m = REP_SEV_RE.search(msg)
            rec154 = ""
            if code == 154:
                m154 = XID_154_RE.search(msg)
                rec154 = m154.group("action").strip() if m154 else msg
            events.append(
                XidEvent(
                    xid_type=ms.group("type").upper(),
                    code=code,
                    pci_bdf=ms.group("bdf"),
                    timestamp=(ms.group("ts") or "").strip(),
                    subcode=sub_m.group(1).upper() if sub_m else "",
                    reported_severity=sev_m.group(1) if sev_m else "",
                    link=int(link_m.group("link")) if link_m else None,
                    context=msg,
                    recovery_action_154=rec154,
                    source_file=filename,
                    raw_line=line.strip(),
                )
            )
            continue

        mg = XID_GENERIC_RE.search(line)
        if mg:
            code = int(mg.group("code"))
            msg = (mg.group("msg") or "").strip()
            # Avoid matching years or random numbers if phrase looks unrelated
            if 1 <= code <= 30000:
                sub_m = SUBCODE_RE.search(msg)
                link_m = LINK_RE.search(msg)
                rec154 = ""
                if code == 154:
                    m154 = XID_154_RE.search(msg)
                    rec154 = m154.group("action").strip() if m154 else msg
                events.append(
                    XidEvent(
                        xid_type=mg.group("type").upper(),
                        code=code,
                        subcode=sub_m.group(1).upper() if sub_m else "",
                        link=int(link_m.group("link")) if link_m else None,
                        context=msg,
                        recovery_action_154=rec154,
                        source_file=filename,
                        raw_line=line.strip(),
                    )
                )

    return events


def parse_sel_events(filename: str, content: str) -> List[SelEvent]:
    sels: List[SelEvent] = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        mp = SEL_PIPE_RE.match(stripped)
        if mp:
            desc = mp.group("desc").strip()
            status = (mp.group("status") or "").strip()
            combined = f"{desc} {status}".lower()
            sev: SeverityLevel = "INFO"
            if any(k in combined for k in ("critical", "fatal", "uncorrectable", "trip", "leak", "fail")):
                sev = "HIGH"
            elif any(k in combined for k in ("non-critical", "warning", "asserted", "degraded", "threshold")):
                sev = "MEDIUM"
            sels.append(
                SelEvent(
                    record_id=mp.group("id").strip(),
                    timestamp=f"{mp.group('date').strip()} {mp.group('time').strip()}",
                    sensor=mp.group("sensor").strip(),
                    event_description=desc,
                    severity=sev,
                    status=status or "Asserted",
                    source_file=filename,
                    raw_line=stripped,
                )
            )
            continue

        ml = SEL_LINE_RE.search(stripped)
        if ml and not re.search(r"\bS?Xid\b", stripped, re.IGNORECASE):
            sev_word = ml.group("sev").upper()
            sev = "HIGH" if sev_word in ("CRITICAL", "FATAL", "FAULT") else "MEDIUM"
            sels.append(
                SelEvent(
                    timestamp=(ml.group("ts") or "").strip(),
                    sensor="BMC_SEL",
                    event_description=stripped[:240],
                    severity=sev,
                    status=sev_word,
                    source_file=filename,
                    raw_line=stripped,
                )
            )
    return sels


def parse_sdr_readings(filename: str, content: str) -> List[SdrReading]:
    sdrs: List[SdrReading] = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        ms = SDR_PIPE_RE.match(stripped)
        if ms:
            st = ms.group("status").strip().lower()
            sev: SeverityLevel = "INFO"
            if st in ("cr", "nr", "lcr", "lnr", "ucr", "unr", "critical"):
                sev = "HIGH"
            elif st in ("nc", "lnc", "unc", "warning"):
                sev = "MEDIUM"
            elif st == "ns":
                sev = "LOW"
            sdrs.append(
                SdrReading(
                    sensor_name=ms.group("name").strip(),
                    reading=ms.group("reading").strip(),
                    unit=(ms.group("unit") or "").strip(),
                    status=st,
                    threshold_info=(ms.group("extra") or "").strip(),
                    severity=sev,
                    source_file=filename,
                    raw_line=stripped,
                )
            )
    return sdrs


def parse_highlights(content: str) -> Tuple[List[str], List[str]]:
    bug_hl: List[str] = []
    onekey_hl: List[str] = []
    for line in content.splitlines():
        s = line.strip()
        if not s or len(s) > 260:
            continue
        if len(bug_hl) < 12 and PATTERNS_BUG_RE.search(s):
            if s not in bug_hl:
                bug_hl.append(s)
        if len(onekey_hl) < 12 and PATTERNS_ONEKEY_RE.search(s):
            if s not in onekey_hl:
                onekey_hl.append(s)
        if len(bug_hl) >= 12 and len(onekey_hl) >= 12:
            break
    return bug_hl, onekey_hl


ANY_DATE_RE = re.compile(
    r"(?:(?<![0-9])\d{4}[-/]\d{2}[-/]\d{2}(?![0-9])|(?<![0-9])\d{2}[-/]\d{2}[-/]\d{4}(?![0-9])|"
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\b)",
    re.IGNORECASE,
)


def normalize_filter_date(raw_date: Optional[str]) -> Optional[str]:
    """Normalize 'today' or 'YYYY-MM-DD' into canonical YYYY-MM-DD using local date."""
    if not raw_date:
        return None
    val = raw_date.strip().lower()
    if not val:
        return None
    if val in ("today", "hari_ini"):
        return datetime.now().astimezone().strftime("%Y-%m-%d")
    try:
        dt = datetime.strptime(val, "%Y-%m-%d")
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return None


def _filter_text_by_date(text: str, filter_date: str) -> str:
    """Keep lines matching filter_date (YYYY-MM-DD / MM/DD/YYYY / syslog Mon DD) plus dateless SDR/context lines."""
    dt = datetime.strptime(filter_date, "%Y-%m-%d")
    yyyy, mm, dd = filter_date.split("-")
    mon_abbr = dt.strftime("%b")
    day_int = str(int(dd))

    target_re = re.compile(
        rf"(?:(?<![0-9]){yyyy}[-/]{mm}[-/]{dd}(?![0-9])|(?<![0-9]){mm}/{dd}/{yyyy}(?![0-9])|(?<![0-9]){dd}[-/]{mm}[-/]{yyyy}(?![0-9])|"
        rf"\b{mon_abbr}\s+{day_int}(?![0-9]))",
        re.IGNORECASE,
    )

    kept: List[str] = []
    in_matching_block = False
    for line in text.splitlines():
        if target_re.search(line):
            kept.append(line)
            in_matching_block = True
        elif ANY_DATE_RE.search(line):
            in_matching_block = False
        else:
            if in_matching_block or SDR_PIPE_RE.match(line):
                kept.append(line)
    return "\n".join(kept)


def parse_all_logs(
    raw_inputs: List[Tuple[str, bytes]],
    disable_redaction: bool = False,
    filter_date: Optional[str] = None,
) -> Dict[str, object]:
    """Extract, redact, classify, and parse all uploaded/collected log files."""
    resolved_date = normalize_filter_date(filter_date)
    extracted = extract_files_universally(raw_inputs)

    total_redaction = RedactionStats(redaction_enabled=not disable_redaction)
    parsed_files: List[ParsedFileInfo] = []
    all_xids: List[XidEvent] = []
    all_sels: List[SelEvent] = []
    all_sdrs: List[SdrReading] = []
    bug_highlights: List[str] = []
    onekey_highlights: List[str] = []
    all_categories: List[str] = []
    excerpts: List[Dict[str, str]] = []

    for rel_path, text in extracted:
        if resolved_date:
            text = _filter_text_by_date(text, resolved_date)
        redacted_text, rstats = redact_sensitive_text(text, disable_redaction)
        total_redaction.ipv4_masked += rstats.ipv4_masked
        total_redaction.ipv6_masked += rstats.ipv6_masked
        total_redaction.mac_masked += rstats.mac_masked

        filename = rel_path.split("/")[-1]
        detected_type, cats = classify_file_and_categories(rel_path, redacted_text)
        xids = parse_xid_events(rel_path, redacted_text)
        sels = parse_sel_events(rel_path, redacted_text)
        sdrs = parse_sdr_readings(rel_path, redacted_text)
        bhl, ohl = parse_highlights(redacted_text)

        all_xids.extend(xids)
        all_sels.extend(sels)
        all_sdrs.extend(sdrs)
        for item in bhl:
            if item not in bug_highlights and len(bug_highlights) < 15:
                bug_highlights.append(item)
        for item in ohl:
            if item not in onekey_highlights and len(onekey_highlights) < 15:
                onekey_highlights.append(item)

        for c in cats:
            if c not in all_categories:
                all_categories.append(c)

        lines = redacted_text.splitlines()
        snippet_lines = [
            ln for ln in lines
            if SNIPPET_PRIORITY_RE.search(ln)
        ][:20]
        if not snippet_lines:
            snippet_lines = lines[:15]
        snippet = "\n".join(snippet_lines)

        parsed_files.append(
            ParsedFileInfo(
                filename=filename,
                relative_path=rel_path,
                size_bytes=len(redacted_text.encode("utf-8", errors="ignore")),
                detected_type=detected_type,
                categories=cats,
                line_count=len(lines),
                xid_count=len(xids),
                sel_count=len(sels),
                sdr_count=len(sdrs),
                snippet=snippet[:2500],
            )
        )
        excerpts.append(
            {
                "file": rel_path,
                "type": detected_type,
                "content": snippet[:3500],
            }
        )

    # Sort parsed_files so files with detected XID/SEL/SDR findings appear first
    parsed_files.sort(
        key=lambda pf: (pf.xid_count + pf.sel_count + pf.sdr_count, pf.line_count),
        reverse=True,
    )
    excerpts.sort(key=lambda ex: len(ex.get("content", "")), reverse=True)

    if not all_categories:
        all_categories = ["ONEKEYLOG"]

    logger.info(
        f"Parsed {len(parsed_files)} files: xids={len(all_xids)}, "
        f"sel={len(all_sels)}, sdr={len(all_sdrs)}, redacted={not disable_redaction}"
    )

    return {
        "files": parsed_files[:150],
        "xid_events": all_xids,
        "sel_events": all_sels,
        "sdr_readings": all_sdrs,
        "bug_highlights": bug_highlights,
        "onekey_highlights": onekey_highlights,
        "categories": all_categories,
        "redaction": total_redaction,
        "excerpts": excerpts[:25],
        "filter_date": resolved_date,
    }
