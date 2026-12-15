"""Gemini API integration & deterministic local fallback for GB200 Triage and Chatbot."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.config import logger, runtime_ai_config, settings
from app.models import (
    ChatMessage,
    ChatResponse,
    DiagnosisResult,
    PolicyMatchResult,
    SdrReading,
    SelEvent,
    SeverityLevel,
    Xid144150DecodeResult,
    XidEvent,
)
from app.xid_catalog import catalog_engine

AVAILABLE_GEMINI_MODELS = [
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-flash-latest",
    "gemini-3.1-pro-preview",
    "gemini-2.5-pro",
]

AVAILABLE_QWEN_MODELS = [
    "qwen-plus",
    "qwen-max",
    "qwen-turbo",
    "qwen3-coder-plus",
    "qwen2.5-72b-instruct",
]

AVAILABLE_CLAUDE_MODELS = [
    "claude-3-5-sonnet-latest",
    "claude-3-7-sonnet-latest",
    "claude-3-5-haiku-latest",
    "claude-3-opus-latest",
]

AVAILABLE_PROVIDERS = ["auto", "qwen_api", "qwen_cli", "gemini", "claude"]


async def _call_claude_api(
    prompt: str,
    system_instruction: Optional[str] = None,
    temperature: float = 0.2,
) -> Optional[Tuple[str, str]]:
    """Call Anthropic Claude Messages API. Returns (text, model) or None on failure."""
    api_key = runtime_ai_config.active_claude_api_key
    if not api_key:
        return None
    model = runtime_ai_config.active_claude_model
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    payload: Dict[str, Any] = {
        "model": model,
        "max_tokens": 1200,
        "temperature": temperature,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system_instruction:
        payload["system"] = system_instruction

    try:
        async with httpx.AsyncClient(timeout=settings.gemini_timeout_sec) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                logger.warning("Claude API returned status %s; falling back.", resp.status_code)
                return None
            data = resp.json()
            blocks = data.get("content") or []
            texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            text = "\n".join(t for t in texts if t).strip()
            return (text, model) if text else None
    except Exception as exc:
        logger.warning("Claude API unreachable (%s); falling back.", exc)
        return None


def is_qwen_cli_available() -> bool:
    return bool(shutil.which(settings.qwen_cli_path))


async def _call_qwen_api(
    system_instruction: str,
    user_prompt: str,
    temperature: float = 0.2,
    json_mode: bool = False,
    timeout_sec: Optional[float] = None,
) -> Optional[Tuple[str, str]]:
    """Call Qwen / DashScope / OpenAI-compatible chat completions API."""
    api_key = runtime_ai_config.active_qwen_api_key
    base_url = runtime_ai_config.active_qwen_base_url
    model = runtime_ai_config.active_qwen_model

    is_local_endpoint = any(h in base_url.lower() for h in ("localhost", "127.0.0.1", "0.0.0.0"))
    if not api_key and not is_local_endpoint:
        return None

    url = f"{base_url}/chat/completions"
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": 4096,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    effective_timeout = timeout_sec or settings.gemini_timeout_sec
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(effective_timeout, connect=5.0)
        ) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                logger.warning(
                    f"Qwen API ({base_url}) returned status {resp.status_code}; falling back."
                )
                return None
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return None
            text = (choices[0].get("message", {}).get("content") or "").strip()
            return (text, model) if text else None
    except Exception as exc:
        logger.warning(f"Qwen API unreachable ({exc}); falling back.")
        return None


async def _call_qwen_cli(
    system_instruction: str,
    user_prompt: str,
    timeout_sec: Optional[float] = None,
) -> Optional[Tuple[str, str]]:
    """Invoke Qwen Code CLI in headless mode (`qwen -p ...`) when installed & authenticated."""
    exe = shutil.which(settings.qwen_cli_path)
    if not exe:
        return None

    combined_prompt = f"{system_instruction}\n\n{user_prompt}"
    effective_timeout = timeout_sec or 45.0
    try:
        proc = await asyncio.create_subprocess_exec(
            exe,
            "-p",
            combined_prompt,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(), timeout=effective_timeout
        )
        if proc.returncode != 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip()[:200]
            logger.warning(f"Qwen CLI exited {proc.returncode}: {err_msg}")
            return None
        text = stdout.decode("utf-8", errors="replace").strip()
        return (text, "qwen-code-cli") if text else None
    except Exception as exc:
        logger.warning(f"Qwen CLI execution failed ({exc}); falling back.")
        return None


async def _call_gemini(
    system_instruction: str,
    user_prompt: str,
    temperature: float = 0.2,
    json_mode: bool = False,
    timeout_sec: Optional[float] = None,
) -> Optional[Tuple[str, str]]:
    """Call Gemini REST API asynchronously; return (text, model) or None on fallback."""
    api_key = runtime_ai_config.active_api_key
    primary_model = runtime_ai_config.active_model
    if not api_key:
        return None

    candidate_models = [primary_model]
    if primary_model != "gemini-3.5-flash-lite":
        candidate_models.append("gemini-3.5-flash-lite")

    payload: Dict[str, Any] = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": 4096,
        },
    }
    if json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"

    effective_timeout = timeout_sec or settings.gemini_timeout_sec
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(effective_timeout, connect=5.0)
        ) as client:
            for idx, model in enumerate(candidate_models):
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model}:generateContent"
                )
                resp = await client.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    json=payload,
                )
                if resp.status_code == 404 and idx + 1 < len(candidate_models):
                    logger.warning(
                        f"Gemini model {model} returned 404; retrying with {candidate_models[idx + 1]}."
                    )
                    continue
                if resp.status_code != 200:
                    logger.warning(
                        f"Gemini API returned status {resp.status_code}; falling back locally."
                    )
                    return None
                data = resp.json()
                candidates = data.get("candidates") or []
                if not candidates:
                    return None
                parts = candidates[0].get("content", {}).get("parts", [])
                text = "".join(
                    p.get("text", "") for p in parts if not p.get("thought")
                ).strip()
                if not text:
                    text = "".join(p.get("text", "") for p in parts).strip()
                if not text:
                    return None
                return text, model
            return None
    except Exception as exc:
        logger.warning(f"Gemini API unreachable ({exc}); using local fallback.")
        return None


async def _call_ai_provider(
    system_instruction: str,
    user_prompt: str,
    temperature: float = 0.2,
    json_mode: bool = False,
    timeout_sec: Optional[float] = None,
) -> Optional[Tuple[str, str, str]]:
    """Route AI call according to active provider: returns (text, ai_mode, model) or None."""
    provider = runtime_ai_config.active_provider

    if provider == "qwen_api":
        res = await _call_qwen_api(system_instruction, user_prompt, temperature, json_mode, timeout_sec)
        return (res[0], "qwen_api", res[1]) if res else None

    if provider == "qwen_cli":
        res = await _call_qwen_cli(system_instruction, user_prompt, timeout_sec)
        return (res[0], "qwen_cli", res[1]) if res else None

    if provider == "gemini":
        res = await _call_gemini(system_instruction, user_prompt, temperature, json_mode, timeout_sec)
        return (res[0], "gemini_api", res[1]) if res else None

    if provider == "claude":
        res = await _call_claude_api(user_prompt, system_instruction, temperature)
        return (res[0], "claude_api", res[1]) if res else None

    # auto: Qwen API -> Qwen CLI -> Gemini API
    if runtime_ai_config.active_qwen_api_key or any(
        h in runtime_ai_config.active_qwen_base_url.lower() for h in ("localhost", "127.0.0.1")
    ):
        res = await _call_qwen_api(system_instruction, user_prompt, temperature, json_mode, timeout_sec)
        if res:
            return res[0], "qwen_api", res[1]

    if is_qwen_cli_available():
        res = await _call_qwen_cli(system_instruction, user_prompt, timeout_sec)
        if res:
            return res[0], "qwen_cli", res[1]

    if runtime_ai_config.active_api_key:
        res = await _call_gemini(system_instruction, user_prompt, temperature, json_mode, timeout_sec)
        if res:
            return res[0], "gemini_api", res[1]

    if runtime_ai_config.active_claude_api_key:
        res = await _call_claude_api(user_prompt, system_instruction, temperature)
        if res:
            return res[0], "claude_api", res[1]

    return None


def compute_overall_severity(
    xids: List[XidEvent],
    policies: List[PolicyMatchResult],
    decodes: List[Xid144150DecodeResult],
    sels: List[SelEvent],
    sdrs: List[SdrReading],
) -> SeverityLevel:
    for d in decodes:
        if "fatal" in (d.severity or "").lower() and "non-fatal" not in (d.severity or "").lower():
            return "HIGH"
        if "link fatal" in (d.severity or "").lower():
            return "HIGH"
    for p in policies:
        if (p.job_disruption or "").strip().lower() == "yes":
            return "HIGH"
        if p.in_operation_action in ("RESET_GPU", "RETURN_TO_PROVIDER", "RESTART_BM"):
            return "HIGH"

    critical_xids = {48, 62, 64, 74, 79, 95, 110, 119, 120, 140, 143, 150, 158, 161, 167, 173, 175, 179, 181, 184}
    if any(ev.code in critical_xids for ev in xids):
        return "HIGH"
    if any(s.severity == "HIGH" for s in sels) or any(r.severity == "HIGH" for r in sdrs):
        return "HIGH"

    if xids or any(s.severity == "MEDIUM" for s in sels) or any(r.severity == "MEDIUM" for r in sdrs):
        return "MEDIUM"
    if sels or sdrs:
        return "LOW"
    return "INFO"


def _build_local_triage_narrative(
    rack_identity: str,
    overall_severity: SeverityLevel,
    xids: List[XidEvent],
    policies: List[PolicyMatchResult],
    decodes: List[Xid144150DecodeResult],
    sels: List[SelEvent],
    sdrs: List[SdrReading],
    bug_hl: List[str],
    onekey_hl: List[str],
    file_count: int,
) -> Tuple[str, str]:
    unique_xids = sorted({ev.code for ev in xids})
    high_sel = [s for s in sels if s.severity == "HIGH"]
    high_sdr = [r for r in sdrs if r.severity in ("HIGH", "MEDIUM")]

    # Executive Summary
    summary_parts: List[str] = [
        f"Triase otomatis untuk tray **{rack_identity}** telah menganalisa {file_count} berkas log "
        f"dengan tingkat keparahan keseluruhan **{overall_severity}**."
    ]
    if unique_xids:
        xid_str = ", ".join(f"XID {c}" for c in unique_xids)
        summary_parts.append(
            f"Terdeteksi {len(xids)} event XID ({xid_str})."
        )
    else:
        summary_parts.append("Tidak ditemukan event NVIDIA XID pada berkas log yang dianalisa.")

    if policies:
        pm = policies[0]
        disrupt = "berdampak gangguan job" if pm.job_disruption.lower() == "yes" else "belum menyebabkan gangguan job langsung"
        summary_parts.append(
            f"Aturan XID Parsing Policy Priority #{pm.priority_order} (**{pm.category} / {pm.sub_category}**) "
            f"terpenuhi ({disrupt}), dengan aksi operasional utama `{pm.in_operation_action}` dan investigasi `{pm.investigatory_action}`."
        )
    if high_sel or high_sdr:
        summary_parts.append(
            f"Korelasi BMC/telemetry mencatat {len(high_sel)} event SEL kritis dan {len(high_sdr)} anomali sensor SDR."
        )

    # Root Cause Diagnosis
    rc_lines: List[str] = []
    if policies:
        pm = policies[0]
        rc_lines.append(
            f"1. **Klasifikasi Policy ({pm.category} — {pm.sub_category})**: {pm.comments or 'Sesuai kombinasi XID pada Xid-Catalog.xlsx.'}"
        )
        if pm.xid_154_override:
            rc_lines.append(
                f"   - **XID 154 Recovery State**: GPU driver melaporkan transisi recovery action `{pm.xid_154_override}`."
            )

    if decodes:
        for dec in decodes:
            rc_lines.append(
                f"2. **Decode Register NVLink5 XID {dec.xid} ({dec.subcode})**: "
                f"Link `{dec.link if dec.link is not None else 'N/A'}`, `IntrInfo={dec.intr_info}` ({dec.matched_version}), "
                f"`ErrorStatus={dec.error_status or '-'}` → Severity `{dec.severity}` ({dec.hw_sw}). "
                f"Dampak: {dec.local_remote.replace(chr(10), ' ')}"
            )

    if not policies and unique_xids:
        for code in unique_xids[:6]:
            info = catalog_engine.lookup_xid(code)
            rc_lines.append(
                f"- **XID {code} ({info.get('mnemonic')})**: {info.get('description')} "
                f"{info.get('trigger', '')[:220]}".strip()
            )

    if high_sel:
        sel_txt = "; ".join(f"[{s.sensor}] {s.event_description}" for s in high_sel[:3])
        rc_lines.append(f"- **Korelasi BMC SEL**: {sel_txt}")

    if high_sdr:
        sdr_txt = "; ".join(
            f"{r.sensor_name}={r.reading} {r.unit} ({r.status})" for r in high_sdr[:4]
        )
        rc_lines.append(f"- **Anomali Sensor SDR**: {sdr_txt}")

    if bug_hl:
        rc_lines.append(f"- **Indikator nvidia-bug-report**: {bug_hl[0]}")
    if onekey_hl:
        rc_lines.append(f"- **Indikator onekeylog**: {onekey_hl[0]}")

    if not rc_lines:
        rc_lines.append(
            "Tidak ditemukan indikasi fault perangkat keras/driver kritis pada log yang diunggah. "
            "Sistem tampak beroperasi normal; lakukan pemantauan berkala."
        )

    return " ".join(summary_parts), "\n".join(rc_lines)


async def synthesize_triage(
    rack_identity: str,
    overall_severity: SeverityLevel,
    xids: List[XidEvent],
    policies: List[PolicyMatchResult],
    decodes: List[Xid144150DecodeResult],
    sels: List[SelEvent],
    sdrs: List[SdrReading],
    bug_hl: List[str],
    onekey_hl: List[str],
    file_count: int,
    excerpts: List[Dict[str, str]],
) -> Tuple[str, str, str, str]:
    """Return (executive_summary, root_cause_diagnosis, ai_mode, ai_model)."""
    local_exec, local_rc = _build_local_triage_narrative(
        rack_identity=rack_identity,
        overall_severity=overall_severity,
        xids=xids,
        policies=policies,
        decodes=decodes,
        sels=sels,
        sdrs=sdrs,
        bug_hl=bug_hl,
        onekey_hl=onekey_hl,
        file_count=file_count,
    )

    context_payload = {
        "rack_identity": rack_identity,
        "overall_severity": overall_severity,
        "xids_detected": [
            {
                "code": e.code,
                "pci_bdf": e.pci_bdf,
                "subcode": e.subcode,
                "link": e.link,
                "intr_info": e.intr_info,
                "error_status": e.error_status,
                "raw": e.raw_line[:220],
            }
            for e in xids[:20]
        ],
        "policy_matches": [p.model_dump() for p in policies],
        "decodes_144_150": [d.model_dump() for d in decodes[:10]],
        "sel_critical_or_warn": [s.model_dump() for s in sels if s.severity in ("HIGH", "MEDIUM")][:10],
        "sdr_anomalies": [r.model_dump() for r in sdrs if r.severity in ("HIGH", "MEDIUM")][:10],
        "bug_report_highlights": bug_hl[:8],
        "onekeylog_highlights": onekey_hl[:8],
        "excerpts": excerpts[:3],
    }

    system_inst = (
        "Anda adalah Senior NVIDIA GB200 / Grace-Blackwell Data Center Reliability Engineer. "
        "Berikan analisa triase log dalam Bahasa Indonesia yang teknis, presisi, dan ringkas. "
        "Jangan mengarang angka/XID yang tidak ada di data. Selalu hormati hasil pencocokan "
        "Xid-Catalog.xlsx (XID Parsing Policy, XID 144-150 Decode, dan Guidance Classes). "
        "Balas strictly dalam JSON dengan key: executive_summary (string) dan root_cause_diagnosis (string)."
    )
    user_prompt = (
        "Analisa konteks hasil parsing log NVIDIA GB200 berikut dan hasilkan "
        "executive_summary (2-4 kalimat padat) serta root_cause_diagnosis (poin-poin root cause teknis):\n"
        + json.dumps(context_payload, ensure_ascii=False)
    )

    ai_res = await _call_ai_provider(
        system_instruction=system_inst,
        user_prompt=user_prompt,
        temperature=0.15,
        json_mode=True,
        timeout_sec=settings.gemini_triage_timeout_sec,
    )
    if ai_res:
        raw_text, ai_mode_name, model_name = ai_res
        cleaned_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE)
        try:
            parsed = json.loads(cleaned_json)
            if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                parsed = parsed[0]
            if isinstance(parsed, dict):
                exec_sum = (parsed.get("executive_summary") or "").strip()
                rc_diag = (parsed.get("root_cause_diagnosis") or "").strip()
                if exec_sum and rc_diag:
                    return exec_sum, rc_diag, ai_mode_name, model_name
        except json.JSONDecodeError:
            logger.warning("AI provider returned non-JSON triage output; keeping local narrative.")

    return local_exec, local_rc, "local_fallback", "deterministic-gb200-engine"


def _local_chatbot_reply(
    question: str,
    diagnosis: Optional[DiagnosisResult],
    selected_excerpts: List[str],
    custom_context: str,
) -> Tuple[str, List[int]]:
    from app.log_parser import parse_xid_events

    q_lower = question.lower()
    mentioned_xids = [int(m) for m in re.findall(r"\bxid\s*#?(\d{1,4})\b", q_lower)]

    diag_xids: List[int] = []
    if diagnosis:
        diag_xids = sorted({ev.code for ev in diagnosis.xid_events})

    ctx_events: List[XidEvent] = []
    ctx_blob = "\n".join(
        ([custom_context] if custom_context.strip() else []) + list(selected_excerpts)
    )
    if ctx_blob.strip():
        ctx_events = parse_xid_events("attached_context", ctx_blob)
    ctx_xids = sorted({ev.code for ev in ctx_events})

    target_xids = sorted(set(mentioned_xids or diag_xids or ctx_xids))
    lines: List[str] = []

    if diagnosis:
        lines.append(
            f"**Konteks Diagnosa Aktif (`{diagnosis.rack_identity}` | Severity: `{diagnosis.overall_severity}`)**"
        )
        if diagnosis.policy_matches:
            pm = diagnosis.policy_matches[0]
            lines.append(
                f"- **Policy Match (#{pm.priority_order})**: `{pm.category} / {pm.sub_category}` "
                f"→ In-Op: `{pm.in_operation_action}`, Investigatory: `{pm.investigatory_action}`."
            )
    elif custom_context.strip() or selected_excerpts:
        lines.append("**Konteks Log Terlampir Dianalisa Secara Otomatis (Local Engine)**")
        if ctx_events:
            ctx_policies = catalog_engine.match_parsing_policy(ctx_events)
            if ctx_policies:
                pm = ctx_policies[0]
                lines.append(
                    f"- **Policy Match (#{pm.priority_order})**: `{pm.category} / {pm.sub_category}` "
                    f"→ In-Op: `{pm.in_operation_action}`, Investigatory: `{pm.investigatory_action}`."
                )
            for ev in ctx_events:
                if 144 <= ev.code <= 150:
                    dec = catalog_engine.decode_144_150(ev)
                    if dec:
                        lines.append(
                            f"- **Decode XID {dec.xid} ({dec.subcode})**: Link `{dec.link}`, "
                            f"`IntrInfo={dec.intr_info}` → `{dec.severity}` ({dec.hw_sw}) | "
                            f"Action: `{dec.in_operation_action}` / `{dec.investigatory_action}`."
                        )

    if target_xids:
        lines.append("\n**Referensi Katalog XID (`Xid-Catalog.xlsx`)**:")
        for code in target_xids[:6]:
            info = catalog_engine.lookup_xid(code)
            lines.append(
                f"- **XID {code} ({info.get('mnemonic')})**: {info.get('description')}\n"
                f"  - *Tenant In-Operation (`{info.get('in_op')}`)*: {info.get('in_op_guidance')}\n"
                f"  - *Tenant Investigatory (`{info.get('inv')}`)*: {info.get('inv_guidance')}"
            )

    if diagnosis and diagnosis.xid_144_150_decodes:
        lines.append("\n**Hasil Decode Register NVLink5 (XID 144–150)**:")
        for dec in diagnosis.xid_144_150_decodes[:4]:
            lines.append(
                f"- XID {dec.xid} `{dec.subcode}` (Link `{dec.link}`, `IntrInfo={dec.intr_info}`, "
                f"`ErrStatus={dec.error_status}`) → `{dec.severity}` ({dec.hw_sw}) | "
                f"Action: `{dec.in_operation_action}` / `{dec.investigatory_action}`."
            )

    if any(k in q_lower for k in ("sop", "langkah", "action", "tindakan", "perbaiki", "fix", "reset")):
        if diagnosis and diagnosis.sop_steps:
            lines.append("\n**Urutan SOP & Action Taken Disarankan**:")
            for st in diagnosis.sop_steps[:6]:
                lines.append(
                    f"{st.step_number}. [{st.phase}] **{st.title}** (`{st.guidance_class}`): {st.action_detail}"
                )

    if any(k in q_lower for k in ("suhu", "thermal", "coolant", "sel", "sdr", "power", "cdu")):
        if diagnosis and (diagnosis.sel_events or diagnosis.sdr_readings):
            lines.append("\n**Ringkasan Telemetry SEL / SDR**:")
            for s in diagnosis.sel_events[:3]:
                lines.append(f"- SEL [{s.severity}] {s.sensor}: {s.event_description}")
            for r in diagnosis.sdr_readings[:4]:
                lines.append(f"- SDR [{r.status}] {r.sensor_name}: {r.reading} {r.unit}")

    if selected_excerpts:
        lines.append(
            f"\n*(Terdapat {len(selected_excerpts)} cuplikan log terpilih yang dilampirkan. "
            "Untuk analisa percakapan AI generatif yang lebih mendalam, isi `GEMINI_API_KEY` di environment atau Pengaturan UI.)*"
        )
    elif not target_xids and not diagnosis:
        lines.append(
            "Silakan pilih hasil diagnosa atau jalankan **Uji Sample GB200** / **Live Log Generator**, "
            "atau sebutkan kode XID spesifik (misalnya: *'Jelaskan XID 149 dan langkah SOP-nya'*)."
        )

    return "\n".join(lines), target_xids


async def answer_chatbot(
    question: str,
    diagnosis: Optional[DiagnosisResult],
    selected_excerpts: List[str],
    custom_context: str,
    history: List[ChatMessage],
) -> ChatResponse:
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    mentioned_xids = [int(m) for m in re.findall(r"\bxid\s*#?(\d{1,4})\b", question.lower())]
    diag_xids = sorted({ev.code for ev in diagnosis.xid_events}) if diagnosis else []
    ref_xids = sorted(set(mentioned_xids or diag_xids))

    if runtime_ai_config.active_api_key or runtime_ai_config.active_qwen_api_key or is_qwen_cli_available() or any(
        h in runtime_ai_config.active_qwen_base_url.lower() for h in ("localhost", "127.0.0.1")
    ):
        ctx_parts: List[str] = []
        if diagnosis:
            ctx_parts.append(
                f"DIAGNOSA AKTIF ({diagnosis.rack_identity}, Severity={diagnosis.overall_severity}):\n"
                f"Executive Summary: {diagnosis.executive_summary}\n"
                f"Root Cause: {diagnosis.root_cause_diagnosis}\n"
                f"Policy Matches: {json.dumps([p.model_dump() for p in diagnosis.policy_matches], ensure_ascii=False)}\n"
                f"144-150 Decodes: {json.dumps([d.model_dump() for d in diagnosis.xid_144_150_decodes], ensure_ascii=False)}\n"
                f"SOP Steps: {json.dumps([s.model_dump() for s in diagnosis.sop_steps], ensure_ascii=False)}"
            )
        if mentioned_xids:
            catalog_refs = [catalog_engine.lookup_xid(c) for c in mentioned_xids[:6]]
            ctx_parts.append("KATALOG XID TERKAIT:\n" + json.dumps(catalog_refs, ensure_ascii=False))
        if selected_excerpts:
            ctx_parts.append("CUPLIKAN LOG TERPILIH:\n" + "\n---\n".join(selected_excerpts[:6]))
        if custom_context.strip():
            ctx_parts.append("KONTEKS TAMBAHAN:\n" + custom_context[:6000])

        hist_text = "\n".join(f"{m.role.upper()}: {m.content}" for m in history[-6:])
        system_inst = (
            "Anda adalah AI Engineer Assistant khusus NVIDIA GB200 NVL72 (Grace-Blackwell, NVLink5, "
            "onekeylog, nvidia-bug-report, IPMI SEL/SDR, dan Xid-Catalog.xlsx). "
            "Jawablah pertanyaan user secara teknis, akurat, dan terstruktur dalam Bahasa Indonesia "
            "berdasarkan konteks diagnosa, XID catalog, SOP/Action Taken, dan cuplikan log."
        )
        prompt = (
            f"{chr(10).join(ctx_parts)}\n\n"
            f"RIWAYAT CHAT:\n{hist_text}\n\n"
            f"PERTANYAAN USER:\n{question}"
        )
        ai_res = await _call_ai_provider(system_inst, prompt, temperature=0.25, json_mode=False)
        if ai_res:
            answer_text, ai_mode_name, model_name = ai_res
            return ChatResponse(
                answer=answer_text,
                ai_mode=ai_mode_name,
                ai_model=model_name,
                referenced_xids=ref_xids,
                timestamp=now_iso,
            )

    local_ans, ref_xids = _local_chatbot_reply(
        question=question,
        diagnosis=diagnosis,
        selected_excerpts=selected_excerpts,
        custom_context=custom_context,
    )
    return ChatResponse(
        answer=local_ans,
        ai_mode="local_fallback",
        ai_model="deterministic-gb200-engine",
        referenced_xids=ref_xids,
        timestamp=now_iso,
    )
