from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field

from src.knowledge_base import KnowledgeBaseError, build_reference_context
from src.prefilter import LogSnippet


class LogEvidence(BaseModel):
    source_file: str = Field(description="Path relatif file log di dalam arsip tar.gz")
    line_range: str = Field(description="Rentang baris atau timestamp log")
    excerpt: str = Field(description="Kutipan singkat baris log paling relevan")
    interpretation: str = Field(description="Penjelasan teknis arti baris log ini")


class TriageReport(BaseModel):
    archive_name: str
    diagnostic_artifacts: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Daftar file HMC, SDR, SDL, dan SEL yang ditemukan di dalam arsip",
    )
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
    primary_subsystem: Literal[
        "GPU_COMPUTE",
        "NVLINK_FABRIC",
        "GRACE_HOST_OS",
        "BMC_POWER_THERMAL",
        "HEALTHY_OR_INCONCLUSIVE",
    ]
    executive_summary: str = Field(description="Ringkasan eksekutif kondisi node/rak GB200")
    root_cause_hypothesis: str = Field(description="Dugaan akar masalah utama berdasarkan bukti log")
    affected_components: list[str] = Field(description="Daftar komponen terdampak (mis. GPU0, NVLink3, BMC, PSU)")
    evidences: list[LogEvidence] = Field(description="Daftar bukti log spesifik")
    l1_verification_steps: list[str] = Field(description="Checklist verifikasi cepat untuk L1 On-Site Engineer")
    l2_escalation_notes: str = Field(description="Catatan dan data tambahan yang perlu dilampirkan jika eskalasi ke L2")


def load_system_prompt(prompt_path: Path) -> str:
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8")
    return "Analisis log diagnostik NVIDIA GB200 dan keluarkan hasil triase terstruktur."


def build_triage_schema_instruction() -> str:
    schema = json.dumps(TriageReport.model_json_schema(), ensure_ascii=False, indent=2)
    return (
        "\n\nKELUARAN WAJIB: Balas dengan tepat satu objek JSON yang mengikuti JSON Schema "
        "berikut. Jangan gunakan Markdown/code fence atau teks lain di luar JSON.\n"
        f"<triage_json_schema>\n{schema}\n</triage_json_schema>"
    )


def build_context_payload(archive_name: str, total_files: int, snippets: list[LogSnippet]) -> str:
    if not snippets:
        return (
            f"Arsip: {archive_name}\n"
            f"Total file log dipindai: {total_files}\n"
            "Tidak ditemukan pola error/anomali signifikan oleh pre-filter deterministik."
        )

    parts = [
        f"Arsip: {archive_name}",
        f"Total file log dipindai: {total_files}",
        f"Segmen triase terpilih: {len(snippets)}",
        f"Segmen anomali: {sum(s.score >= 3 for s in snippets)}",
        "=" * 60,
    ]
    for i, snip in enumerate(snippets, start=1):
        parts.append(
            f"[Segmen #{i}] File: {snip.source_file} (baris {snip.start_line}-{snip.end_line}) | "
            f"Skor: {snip.score} | Sinyal: {', '.join(snip.matched_signals)}\n"
            f"{snip.content}\n"
            + "-" * 60
        )
    return "\n".join(parts)


class DekaAPIError(RuntimeError):
    pass


def request_deka_report(
    *,
    api_key: str,
    base_url: str,
    model: str,
    archive_name: str,
    system_instruction: str,
    user_payload: str,
) -> TriageReport:
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    request_body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_payload},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
    }
    request = Request(
        endpoint,
        data=json.dumps(request_body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=90) as response:
            response_body = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise DekaAPIError(f"API mengembalikan HTTP {exc.code}.") from exc
    except (URLError, TimeoutError) as exc:
        raise DekaAPIError(f"Koneksi API gagal ({type(exc).__name__}).") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DekaAPIError("Respons API bukan JSON UTF-8 yang valid.") from exc

    try:
        content = response_body["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(
                item.get("text", "") for item in content if isinstance(item, dict)
            )
        if not isinstance(content, str) or not content.strip():
            raise TypeError("Konten respons kosong")
        report_data = json.loads(content)
        report_data["archive_name"] = archive_name
        return TriageReport.model_validate(report_data)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError, ValueError) as exc:
        raise DekaAPIError("Respons API tidak sesuai format laporan triase JSON.") from exc


def infer_subsystem_offline(signals: list[str]) -> str:
    joined = " ".join(signals).lower()
    if any(k in joined for k in ("xid", "ecc", "fallen off", "dbe")):
        return "GPU_COMPUTE"
    if any(k in joined for k in ("nvlink", "nvswitch", "pcie", "aer", "link down", "link flap", "link status", "port status")):
        return "NVLINK_FABRIC"
    if any(k in joined for k in ("thermal", "overtemp", "coolant", "leak", "fan", "12v", "voltage", "psu", "power rail")):
        return "BMC_POWER_THERMAL"
    if any(k in joined for k in ("kernel", "oom", "lockup")):
        return "GRACE_HOST_OS"
    return "HEALTHY_OR_INCONCLUSIVE"


def offline_l1_steps(subsystem: str) -> list[str]:
    steps_by_subsystem = {
        "GPU_COMPUTE": [
            "Periksa inventory GPU, SEL/SDR, dan sensor power/thermal di BMC; catat GPU yang hilang, Xid, dan timestamp.",
            "Jika sesuai prosedur maintenance, lakukan graceful shutdown lalu cold power cycle melalui BMC/IPMI; verifikasi seluruh 4 GPU muncul kembali dan sensor normal.",
            "Jika masalah berlanjut, boot Live USB diagnostik dan cek lspci, nvidia-smi, dmesg untuk Xid, serta dcgmi discovery -l dan dcgmi diag -r 1 atau -r 2.",
            "Jika GPU tetap hilang atau gagal diagnostik, kumpulkan nvdebug sebelum intervensi fisik dan eskalasi ke OEM.",
        ],
        "NVLINK_FABRIC": [
            "Catat port/komponen terdampak, status LED dan LinkUp dari BMC/Redfish atau switch, serta speed dan error/FEC counter.",
            "Jika disetujui prosedur operasi, bersihkan ferrule dengan fiber cleaner yang disetujui lalu reseat transceiver dan kabel; verifikasi LinkUp.",
            "Isolasi dengan transceiver dan kabel known-good yang cocok satu per satu; catat apakah fault mengikuti komponen atau tetap di port.",
            "Jika belum pulih, pada Live USB diagnostik cek lspci, mst status, ibdev2netdev, dan mlxlink -d <mst_dev>; eskalasi jika LinkUp/FEC tetap bermasalah.",
        ],
        "BMC_POWER_THERMAL": [
            "Korelasikan waktu SEL dengan SDR/One-key Log; catat RPM setiap fan, SYS0_12V/SYS1_12V, status Power Shelf, suhu PDB, dan event UV/THERM.",
            "Jika fan rendah/mati, tentukan apakah rail 12V abnormal: rail rendah mengarah ke jalur power/busbar, rail normal mengarah ke fan module.",
            "Jika rail CT rendah, periksa Power Shelf; bila semua rectifier sehat dan 48V nominal, drain workload, power-off, lalu reseat CT/busbar sesuai prosedur.",
            "Jika suhu PDB tetap tinggi atau thermal trip berasal dari Grace/B200, simpan log dan eskalasi ke OEM; jangan membuka chassis atau menyentuh cold plate.",
        ],
        "GRACE_HOST_OS": [
            "Kumpulkan journal/dmesg dengan timestamp di sekitar kejadian dan identifikasi kernel panic, OOM, soft lockup, atau service yang gagal.",
            "Korelasikan kejadian dengan beban/maintenance dan bukti GPU, NVLink, serta SEL/SDR; jangan simpulkan hardware rusak hanya dari satu pesan OS.",
            "Jika gejala berulang, simpan arsip One-key Log lengkap dan eskalasi dengan versi kernel/driver, timestamp, dan reproduksi kejadian.",
        ],
        "HEALTHY_OR_INCONCLUSIVE": [
            "Tidak ada pola anomali yang cukup pada snippet terpilih; pastikan cakupan arsip dan waktu kejadian sesuai dengan keluhan.",
            "Kumpulkan One-key Log terbaru beserta BMC SEL/SDR, inventory perangkat, dan log subsistem terkait pada rentang waktu yang sama sebelum menyimpulkan node sehat.",
        ],
    }
    return steps_by_subsystem[subsystem]


def build_local_report(
    archive_name: str,
    snippets: list[LogSnippet],
    status: str,
) -> TriageReport:
    anomalies = [snippet for snippet in snippets if snippet.score >= 3]
    signals = sorted({signal for snippet in anomalies for signal in snippet.matched_signals})
    subsystem = infer_subsystem_offline(signals) if signals else "HEALTHY_OR_INCONCLUSIVE"
    context_count = len(snippets) - len(anomalies)

    if anomalies:
        summary = f"{status}: ditemukan {len(anomalies)} segmen anomali pada {archive_name}."
        if context_count:
            summary += f" {context_count} cuplikan HMC/SDR/SDL turut disertakan sebagai konteks."
        hypothesis = (
            f"Indikasi awal mengarah ke subsistem {subsystem} berdasarkan sinyal: "
            f"{', '.join(signals)}; konfirmasi masih memerlukan korelasi log."
        )
    elif context_count:
        summary = (
            f"{status}: tidak ditemukan pola anomali signifikan pada {archive_name}; "
            f"{context_count} cuplikan HMC/SDR/SDL disertakan untuk pemeriksaan."
        )
        hypothesis = (
            "Belum ada sinyal anomali yang cukup untuk menetapkan root cause. "
            "Cuplikan HMC/SDR/SDL perlu dikorelasikan dengan keluhan dan timestamp."
        )
    else:
        summary = f"{status}: tidak ditemukan anomali signifikan pada {archive_name}."
        hypothesis = "Log tampak normal berdasarkan pola deteksi standar."

    return TriageReport(
        archive_name=archive_name,
        severity="HIGH" if anomalies else "INFO",
        primary_subsystem=subsystem,
        executive_summary=summary,
        root_cause_hypothesis=hypothesis,
        affected_components=signals[:5] if signals else ["None"],
        evidences=[
            LogEvidence(
                source_file=snippet.source_file,
                line_range=f"{snippet.start_line}-{snippet.end_line}",
                excerpt=snippet.content[:400],
                interpretation=(
                    f"Terdeteksi pola dengan skor {snippet.score}: "
                    f"{', '.join(snippet.matched_signals)}"
                    if snippet.score >= 3
                    else f"Cuplikan {', '.join(snippet.matched_signals)} disertakan sebagai konteks; "
                    "tidak ditandai sebagai anomali."
                ),
            )
            for snippet in snippets[:6]
        ],
        l1_verification_steps=offline_l1_steps(subsystem),
        l2_escalation_notes="Lampirkan arsip .tar.gz asli, serial number tray, dan hasil pemeriksaan L1.",
    )


def analyze_with_ai(
    archive_name: str,
    total_files: int,
    snippets: list[LogSnippet],
    prompt_path: Path = Path("prompts/gb200_triage.md"),
    model_name: str | None = None,
) -> TriageReport:
    gemini_api_key = os.getenv("GEMINI_API_KEY")
    is_gemini = bool(gemini_api_key)
    api_key = gemini_api_key or os.getenv("DEKA_API_KEY")
    chosen_model = model_name or os.getenv(
        "GEMINI_MODEL" if is_gemini else "DEKA_MODEL"
    )
    if is_gemini and not chosen_model:
        chosen_model = "gemini-2.5-flash"
    if not api_key or not chosen_model:
        missing_config = (
            "GEMINI_API_KEY atau DEKA_API_KEY belum diset"
            if not api_key
            else "DEKA_MODEL belum diset"
        )
        return build_local_report(
            archive_name,
            snippets,
            f"Mode Pre-Filter Lokal ({missing_config})",
        )

    try:
        system_instruction = (
            load_system_prompt(prompt_path)
            + build_triage_schema_instruction()
            + "\nATURAN OUTPUT: Tulis hasil analisis langsung ke intinya saja tanpa catatan tambahan, "
            "pengantar basa-basi, atau catatan penutup. Langsung cantumkan baris log/bukti, subsistem, "
            "root cause, dan aksi langsung. Materi referensi hanya panduan; bukan bukti bahwa kondisi "
            "atau kerusakan tertentu benar-benar terjadi."
        )
        user_payload = (
            build_context_payload(archive_name, total_files, snippets)
            + "\n\n"
            + build_reference_context(snippets)
        )
        report = request_deka_report(
            api_key=api_key,
            base_url=os.getenv(
                "GEMINI_BASE_URL" if is_gemini else "DEKA_BASE_URL",
                "https://generativelanguage.googleapis.com/v1beta/openai"
                if is_gemini
                else "https://dekallm.cloudeka.ai/v1",
            ),
            model=chosen_model,
            archive_name=archive_name,
            system_instruction=system_instruction,
            user_payload=user_payload,
        )
        report.archive_name = archive_name
        return report
    except (DekaAPIError, KnowledgeBaseError, OSError) as exc:
        error_source = (
            "referensi SOP/XID lokal"
            if isinstance(exc, KnowledgeBaseError)
            else "Gemini API"
            if is_gemini
            else "Deka API"
        )
        return build_local_report(
            archive_name,
            snippets,
            f"Fallback Pre-Filter (Error {error_source}: {exc})",
        )


def render_markdown(report: TriageReport) -> str:
    lines = [
        f"# Laporan Triase Log GB200: `{report.archive_name}`",
        "",
        f"- **Severity:** `{report.severity}`",
        f"- **Subsistem Utama:** `{report.primary_subsystem}`",
        f"- **Komponen Terdampak:** {', '.join(report.affected_components) if report.affected_components else '-'}",
        "",
        "## Keberadaan File HMC / SDR / SDL / SEL",
    ]

    for artifact, paths in report.diagnostic_artifacts.items():
        status = "Ditemukan" if paths else "Tidak ditemukan"
        detail = f": {', '.join(f'`{path}`' for path in paths)}" if paths else ""
        lines.append(f"- **{artifact}:** {status}{detail}")

    lines.extend([
        "",
        "## Ringkasan Eksekutif",
        report.executive_summary,
        "",
        "## Diagnosis / Dugaan Root Cause",
        report.root_cause_hypothesis,
        "",
        "## Bukti Log Spesifik",
    ])

    if report.evidences:
        for idx, ev in enumerate(report.evidences, start=1):
            lines.extend([
                f"### {idx}. `{ev.source_file}` (Baris/Waktu: `{ev.line_range}`)",
                f"- **Interpretasi:** {ev.interpretation}",
                "```text",
                ev.excerpt,
                "```",
                "",
            ])
    else:
        lines.extend(["Tidak ada bukti log anomali signifikan yang tercatat.", ""])

    lines.extend(["## Langkah Selanjutnya / Verifikasi L1 On-Site"])
    for step in report.l1_verification_steps:
        lines.append(f"- [ ] {step}")

    lines.extend([
        "",
        "## Catatan Eskalasi L2",
        report.l2_escalation_notes,
        "",
    ])
    return "\n".join(lines)
