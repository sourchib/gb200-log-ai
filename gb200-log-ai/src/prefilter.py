from __future__ import annotations

import re
from dataclasses import dataclass

from src.extractor import DIAGNOSTIC_ARTIFACTS, ExtractedLogFile

CRITICAL_PATTERNS: list[tuple[str, int]] = [
    (r"\bXid\b.*?\b\d+\b", 10),
    (r"fallen off the bus", 10),
    (r"uncorrectable\s+ecc|double[-\s]?bit\s+ecc|\bdbe\b", 10),
    (r"nvlink.*?(down|error|fail|training|reset|link\s+flap)", 9),
    (r"nvswitch.*?(error|fail|fatal|critical)", 9),
    (r"\b(?:link|port)\s*(?:(?:state|status)\s*)?[:=]?\s*(?:is\s*)?(?:down|inactive|not\s+up)\b|\blink\s+flap", 9),
    (r"thermal\s+trip|overtemp|critical\s+temp|leak\s+detect|coolant", 9),
    (r"\bfan\d*\b.*?(?:0\s*rpm|lower\s+critical|low\s*rpm|failed|fault)", 9),
    (r"\b(?:sys[01]_12v|12v)\b.*?(?:low|under.?voltage|below|fault|critical)", 9),
    (r"\b(?:under.?voltage|input\s+lost|power\s+rail\s+fault|psu.{0,30}(?:fault|failure))\b", 9),
    (r"pcie.*?(aer|fatal|uncorrected|timeout|link\s+down)", 8),
    (r"kernel\s+panic|soft\s+lockup|out\s+of\s+memory|oom-killer", 8),
    (r"\b(fatal|critical|emerg|alert|segfault|hardware\s+error|mce)\b", 6),
    (r"\b(error|err|fail|failed|timeout|degraded|offline|fault)\b", 3),
]

COMPILED_PATTERNS = [(re.compile(pat, re.IGNORECASE), score) for pat, score in CRITICAL_PATTERNS]

IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")
TELEMETRY_CONTEXT_RE = re.compile(
    r"\b(sensor|fan|rpm|voltage|volt|temperature|thermal|power|status|health|"
    r"event|alarm|xid|warning|critical|normal|upper|lower)\b",
    re.IGNORECASE,
)


@dataclass
class LogSnippet:
    source_file: str
    start_line: int
    end_line: int
    score: int
    matched_signals: list[str]
    content: str


def redact_sensitive(text: str) -> str:
    text = IPV4_RE.sub("[REDACTED_IP]", text)
    text = MAC_RE.sub("[REDACTED_MAC]", text)
    return text


def score_line(line: str) -> tuple[int, list[str]]:
    total = 0
    signals: list[str] = []
    for regex, weight in COMPILED_PATTERNS:
        m = regex.search(line)
        if m:
            total += weight
            signals.append(m.group(0)[:40])
    return total, signals


def extract_anomaly_snippets(
    log_files: list[ExtractedLogFile],
    before_lines: int = 10,
    after_lines: int = 20,
    max_snippets: int = 25,
    redact: bool = True,
) -> list[LogSnippet]:
    if max_snippets <= 0:
        return []

    all_snippets: list[LogSnippet] = []
    diagnostic_contexts: dict[str, LogSnippet] = {}

    for lf in log_files:
        try:
            lines = lf.full_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            continue

        artifact = next(
            (
                name
                for name in ("HMC", "SDR", "SDL", "SEL")
                if DIAGNOSTIC_ARTIFACTS[name].search(lf.relative_path)
            ),
            None,
        )
        if artifact and artifact not in diagnostic_contexts:
            matching_lines = [
                index for index, line in enumerate(lines) if TELEMETRY_CONTEXT_RE.search(line)
            ]
            selected_lines = (
                matching_lines[:40]
                if matching_lines
                else list(range(min(20, len(lines))))
            )
            if selected_lines:
                context = "\n".join(
                    f"{line + 1}: {lines[line][:500]}" for line in selected_lines
                )[:12000]
                if redact:
                    context = redact_sensitive(context)
                diagnostic_contexts[artifact] = LogSnippet(
                    source_file=lf.relative_path,
                    start_line=selected_lines[0] + 1,
                    end_line=selected_lines[-1] + 1,
                    score=1,
                    matched_signals=[f"{artifact} telemetry context"],
                    content=context,
                )

        windows: list[tuple[int, int, int, set[str]]] = []
        for idx, line in enumerate(lines):
            sc, sigs = score_line(line)
            if sc >= 3:
                start = max(0, idx - before_lines)
                end = min(len(lines) - 1, idx + after_lines)
                if windows and start <= windows[-1][1] + 3:
                    prev_s, prev_e, prev_sc, prev_sigs = windows[-1]
                    windows[-1] = (prev_s, max(prev_e, end), max(prev_sc, sc), prev_sigs | set(sigs))
                else:
                    windows.append((start, end, sc, set(sigs)))

        for start, end, sc, sigs in windows:
            chunk = "\n".join(f"{ln + 1}: {lines[ln]}" for ln in range(start, end + 1))
            if redact:
                chunk = redact_sensitive(chunk)
            all_snippets.append(
                LogSnippet(
                    source_file=lf.relative_path,
                    start_line=start + 1,
                    end_line=end + 1,
                    score=sc,
                    matched_signals=sorted(sigs)[:6],
                    content=chunk,
                )
            )

    all_snippets.sort(key=lambda s: (-s.score, s.source_file, s.start_line))
    contexts = [
        diagnostic_contexts[name]
        for name in ("HMC", "SDR", "SDL", "SEL")
        if name in diagnostic_contexts
    ][:max_snippets]
    anomaly_limit = max(0, max_snippets - len(contexts))
    return all_snippets[:anomaly_limit] + contexts
