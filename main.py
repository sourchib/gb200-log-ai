"""FastAPI + Uvicorn entrypoint for NVIDIA GB200 Log Collector, Generator & AI Triage."""

from __future__ import annotations

import html
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import anyio
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.ai_service import (
    AVAILABLE_CLAUDE_MODELS,
    AVAILABLE_GEMINI_MODELS,
    AVAILABLE_PROVIDERS,
    AVAILABLE_QWEN_MODELS,
    answer_chatbot,
    compute_overall_severity,
    is_qwen_cli_available,
    synthesize_triage,
)
from app.config import BASE_DIR, logger, runtime_ai_config, settings
from app.kaytus_catalog import (
    KAYTUS_ENTERPRISE_OID,
    KAYTUS_OID_GROUPS,
    KAYTUS_TRAP_ALERTS,
    build_kaytus_sop_steps,
    match_kaytus_traps,
)
from app.log_generator import (
    ALL_SCENARIOS,
    KAYTUS_SCENARIOS,
    SCENARIOS,
    generate_live_gb200_logs,
    package_generated_tar_gz,
)
from app.log_parser import collect_from_local_paths, parse_all_logs
from app.models import (
    AIConfigRequest,
    AIConfigResponse,
    ChatRequest,
    ChatResponse,
    DiagnosisHistoryItem,
    DiagnosisResult,
    GenerateLogRequest,
    GenerateLogResponse,
    Xid144150DecodeResult,
    XidEvent,
)
from app.sample_data import build_sample_gb200_bundle, build_sample_kaytus_bundle
from app.storage import storage
from app.xid_catalog import catalog_engine

app = FastAPI(
    title=settings.app_name,
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_and_audit(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


static_dir = BASE_DIR / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

templates_dir = BASE_DIR / "templates"


def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}{'*' * (len(key) - 8)}{key[-4:]}"


def _render_index() -> str:
    html_path = templates_dir / "index.html"
    content = html_path.read_text(encoding="utf-8")
    replacements = {
        "{{APP_TITLE}}": html.escape(settings.app_short_title),
        "{{APP_SUBTITLE}}": html.escape(settings.app_subtitle),
        "{{DEFAULT_RACK}}": html.escape(settings.default_rack_identity),
        "{{CATALOG_SOURCE}}": html.escape(catalog_engine.source),
        "{{APP_VERSION}}": html.escape(__version__),
    }
    for k, v in replacements.items():
        content = content.replace(k, v)
    return content


async def _run_triage_pipeline(
    raw_inputs: List[Tuple[str, bytes]],
    rack_identity: str,
    disable_redaction: bool,
    filter_date: Optional[str] = None,
) -> DiagnosisResult:
    if not raw_inputs:
        raise HTTPException(
            status_code=400,
            detail="Tidak ada file log atau path lokal yang valid untuk dianalisa.",
        )

    try:
        parsed = await anyio.to_thread.run_sync(
            parse_all_logs, raw_inputs, disable_redaction, filter_date
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(f"Unexpected error during log parsing: {exc}")
        raise HTTPException(
            status_code=500,
            detail=f"Terjadi kesalahan saat memproses file log: {exc}",
        ) from exc

    xid_events: List[XidEvent] = parsed["xid_events"]  # type: ignore[assignment]
    sel_events = parsed["sel_events"]  # type: ignore[assignment]
    sdr_readings = parsed["sdr_readings"]  # type: ignore[assignment]
    bug_hl: List[str] = parsed["bug_highlights"]  # type: ignore[assignment]
    onekey_hl: List[str] = parsed["onekey_highlights"]  # type: ignore[assignment]
    excerpts: List[Dict[str, str]] = parsed["excerpts"]  # type: ignore[assignment]

    # Decode XID 144-150
    decodes_144_150: List[Xid144150DecodeResult] = []
    seen_decode_keys = set()
    for ev in xid_events:
        if 144 <= ev.code <= 150:
            dec = catalog_engine.decode_144_150(ev)
            if dec:
                dkey = (dec.xid, dec.subcode, dec.link, dec.intr_info, dec.error_status)
                if dkey not in seen_decode_keys:
                    seen_decode_keys.add(dkey)
                    decodes_144_150.append(dec)

    # Match XID Parsing Policy
    policy_matches = catalog_engine.match_parsing_policy(xid_events)

    # Individual catalog details for all unique XIDs
    unique_codes = sorted({ev.code for ev in xid_events})
    xid_catalog_details = [catalog_engine.lookup_xid(c) for c in unique_codes]

    has_thermal_alert = any(r.severity in ("HIGH", "MEDIUM") for r in sdr_readings)
    has_sel_critical = any(s.severity == "HIGH" for s in sel_events)

    sop_steps = catalog_engine.build_sop_steps(
        events=xid_events,
        policy_matches=policy_matches,
        decodes_144_150=decodes_144_150,
        has_thermal_or_power_alert=has_thermal_alert,
        has_sel_critical=has_sel_critical,
    )

    kaytus_blob = "\n".join(
        [rack_identity]
        + [str(x) for x in parsed.get("sel_events", [])]
        + [str(x) for x in parsed.get("sdr_readings", [])]
        + [str(x) for x in parsed.get("onekeylog_highlights", [])]
        + [str(x) for x in parsed.get("excerpts", [])]
    )
    if "kaytus" in kaytus_blob.lower():
        matched_traps = match_kaytus_traps(kaytus_blob)
        kaytus_steps = build_kaytus_sop_steps(matched_traps, start_step=1)
        if kaytus_steps:
            sop_steps = kaytus_steps

    overall_sev = compute_overall_severity(
        xids=xid_events,
        policies=policy_matches,
        decodes=decodes_144_150,
        sels=sel_events,
        sdrs=sdr_readings,
    )

    exec_summary, rc_diag, ai_mode, ai_model = await synthesize_triage(
        rack_identity=rack_identity,
        overall_severity=overall_sev,
        xids=xid_events,
        policies=policy_matches,
        decodes=decodes_144_150,
        sels=sel_events,
        sdrs=sdr_readings,
        bug_hl=bug_hl,
        onekey_hl=onekey_hl,
        file_count=len(parsed["files"]),  # type: ignore[arg-type]
        excerpts=excerpts,
    )

    local_now = datetime.now().astimezone()
    diag_id = f"diag-{local_now.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    result = DiagnosisResult(
        id=diag_id,
        created_at=local_now.isoformat(timespec="seconds"),
        rack_identity=rack_identity or settings.default_rack_identity,
        overall_severity=overall_sev,
        categories=parsed["categories"],  # type: ignore[arg-type]
        ai_mode=ai_mode,
        ai_model=ai_model,
        catalog_source=catalog_engine.source,
        filter_date=parsed.get("filter_date"),  # type: ignore[arg-type]
        redaction=parsed["redaction"],  # type: ignore[arg-type]
        executive_summary=exec_summary,
        root_cause_diagnosis=rc_diag,
        sop_steps=sop_steps,
        policy_matches=policy_matches,
        xid_144_150_decodes=decodes_144_150,
        xid_events=xid_events[:200],
        xid_catalog_details=xid_catalog_details,
        sel_events=sel_events[:200],
        sdr_readings=sdr_readings[:200],
        bug_report_highlights=bug_hl,
        onekeylog_highlights=onekey_hl,
        files=parsed["files"],  # type: ignore[arg-type]
        log_excerpts=excerpts[:20],
    )
    storage.save_diagnosis(result)
    return result


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    return HTMLResponse(content=_render_index())


@app.get("/health")
async def health() -> Dict[str, object]:
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": __version__,
        "catalog_source": catalog_engine.source,
        "catalog_xids": len(catalog_engine.xids),
        "catalog_policies": len(catalog_engine.policies),
        "ai_mode": "gemini_api" if runtime_ai_config.active_api_key else "local_fallback",
        "ai_source": runtime_ai_config.source,
        "ai_model": runtime_ai_config.active_model,
        "data_dir": str(settings.data_dir),
    }


def _build_ai_config_response() -> AIConfigResponse:
    gem_key = runtime_ai_config.active_api_key
    qwen_key = runtime_ai_config.active_qwen_api_key
    claude_key = runtime_ai_config.active_claude_api_key
    qwen_cli_ok = is_qwen_cli_available()
    configured = bool(gem_key or qwen_key or claude_key or qwen_cli_ok)
    return AIConfigResponse(
        configured=configured,
        provider=runtime_ai_config.active_provider,
        source=runtime_ai_config.source,
        model=runtime_ai_config.active_model,
        masked_key=_mask_key(gem_key),
        qwen_configured=bool(qwen_key),
        qwen_cli_available=qwen_cli_ok,
        qwen_base_url=runtime_ai_config.active_qwen_base_url,
        qwen_model=runtime_ai_config.active_qwen_model,
        qwen_masked_key=_mask_key(qwen_key),
        claude_configured=bool(claude_key),
        claude_model=runtime_ai_config.active_claude_model,
        claude_masked_key=_mask_key(claude_key),
        available_providers=AVAILABLE_PROVIDERS,
        available_models=AVAILABLE_GEMINI_MODELS,
        available_qwen_models=AVAILABLE_QWEN_MODELS,
        available_claude_models=AVAILABLE_CLAUDE_MODELS,
    )


@app.get("/api/config/ai", response_model=AIConfigResponse)
async def get_ai_config() -> AIConfigResponse:
    return _build_ai_config_response()


@app.post("/api/config/ai", response_model=AIConfigResponse)
async def update_ai_config(req: AIConfigRequest) -> AIConfigResponse:
    if req.clear_override:
        runtime_ai_config.clear_override()
    else:
        runtime_ai_config.set_config(
            provider=req.provider,
            api_key=req.api_key,
            model=req.model,
            qwen_api_key=req.qwen_api_key,
            qwen_base_url=req.qwen_base_url,
            qwen_model=req.qwen_model,
            claude_api_key=req.claude_api_key,
            claude_model=req.claude_model,
        )
    logger.info(
        f"AI config updated: provider={runtime_ai_config.active_provider}, "
        f"source={runtime_ai_config.source}"
    )
    return _build_ai_config_response()


@app.post("/api/triage/analyze", response_model=DiagnosisResult)
async def analyze_logs(
    files: List[UploadFile] = File(default=[]),
    local_paths: str = Form(default=""),
    rack_identity: str = Form(default=settings.default_rack_identity),
    disable_redaction: bool = Form(default=False),
    filter_date: str = Form(default=""),
) -> DiagnosisResult:
    raw_inputs: List[Tuple[str, bytes]] = []
    total_bytes = 0

    for uf in files:
        content = await uf.read()
        if not content and not uf.filename:
            continue
        total_bytes += len(content)
        if total_bytes > settings.max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Total ukuran upload melebihi batas {settings.max_upload_bytes // (1024 * 1024)} MB.",
            )
        raw_inputs.append((uf.filename or "uploaded_log", content))

    if local_paths.strip():
        path_list = [
            p.strip()
            for chunk in local_paths.splitlines()
            for p in chunk.split(",")
            if p.strip()
        ]
        try:
            local_collected = await anyio.to_thread.run_sync(
                collect_from_local_paths, path_list
            )
            raw_inputs.extend(local_collected)
        except (PermissionError, FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return await _run_triage_pipeline(
        raw_inputs=raw_inputs,
        rack_identity=rack_identity.strip() or settings.default_rack_identity,
        disable_redaction=disable_redaction,
        filter_date=filter_date.strip() or None,
    )


@app.post("/api/triage/sample", response_model=DiagnosisResult)
async def analyze_sample(
    rack_identity: str = Form(default=settings.default_rack_identity),
    disable_redaction: bool = Form(default=False),
    platform: str = Form(default="gb200"),
) -> DiagnosisResult:
    plat = (platform or "gb200").strip().lower()
    default_rack = "KAYTUS-NF5468-NODE01" if plat == "kaytus" else settings.default_rack_identity
    rack = rack_identity.strip() or default_rack
    sample_inputs = (
        build_sample_kaytus_bundle(rack)
        if plat == "kaytus"
        else build_sample_gb200_bundle(rack)
    )
    return await _run_triage_pipeline(
        raw_inputs=sample_inputs,
        rack_identity=rack,
        disable_redaction=disable_redaction,
    )


@app.post("/api/triage/analyze-text", response_model=DiagnosisResult)
async def analyze_text_logs(
    payload: Dict[str, object] = Body(...),
) -> DiagnosisResult:
    files_map = payload.get("files")
    if not isinstance(files_map, dict) or not files_map:
        raise HTTPException(status_code=400, detail="Payload 'files' tidak boleh kosong.")
    rack = str(payload.get("rack_identity") or settings.default_rack_identity).strip()
    disable_redaction = bool(payload.get("disable_redaction", False))
    filter_date_val = str(payload.get("filter_date") or "").strip() or None
    raw_inputs: List[Tuple[str, bytes]] = [
        (str(name), str(content).encode("utf-8"))
        for name, content in files_map.items()
    ]
    return await _run_triage_pipeline(
        raw_inputs=raw_inputs,
        rack_identity=rack,
        disable_redaction=disable_redaction,
        filter_date=filter_date_val,
    )


@app.get("/api/history", response_model=List[DiagnosisHistoryItem])
async def list_history(limit: int = 50) -> List[DiagnosisHistoryItem]:
    return storage.list_history(limit=min(max(limit, 1), 200))


@app.get("/api/history/{diag_id}", response_model=DiagnosisResult)
async def get_history_detail(diag_id: str) -> DiagnosisResult:
    res = storage.get_diagnosis(diag_id)
    if not res:
        raise HTTPException(status_code=404, detail="Riwayat diagnosa tidak ditemukan.")
    return res


@app.delete("/api/history")
async def clear_all_history() -> Dict[str, int]:
    removed = storage.clear_all_diagnoses()
    return {"deleted_count": removed}


@app.delete("/api/history/{diag_id}")
async def delete_history_item(diag_id: str) -> Dict[str, bool]:
    deleted = storage.delete_diagnosis(diag_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Riwayat diagnosa tidak ditemukan.")
    return {"deleted": True}


@app.get("/api/catalog/xid/{code}")
async def lookup_xid_catalog(code: int) -> Dict[str, object]:
    return catalog_engine.lookup_xid(code)


@app.get("/api/catalog/kaytus")
async def get_kaytus_catalog() -> Dict[str, object]:
    return {
        "enterprise_oid": KAYTUS_ENTERPRISE_OID,
        "oid_groups": KAYTUS_OID_GROUPS,
        "trap_alerts": KAYTUS_TRAP_ALERTS,
    }


@app.get("/api/dashboard/summary")
async def get_dashboard_summary() -> Dict[str, object]:
    items = storage.list_history(limit=200)
    sev_counts = {"HIGH": 0, "MEDIUM": 0, "LOW": 0, "INFO": 0}
    gb200_count = 0
    kaytus_count = 0
    for it in items:
        sev_counts[it.overall_severity] = sev_counts.get(it.overall_severity, 0) + 1
        if "kaytus" in it.rack_identity.lower():
            kaytus_count += 1
        else:
            gb200_count += 1
    return {
        "total_diagnoses": len(items),
        "severity_counts": sev_counts,
        "platform_counts": {"gb200": gb200_count, "kaytus": kaytus_count},
        "recent": [it.model_dump() for it in items[:8]],
    }


@app.get("/api/generator/scenarios")
async def get_generator_scenarios(platform: Optional[str] = None) -> Dict[str, str]:
    if platform == "kaytus":
        return KAYTUS_SCENARIOS
    if platform == "gb200":
        return SCENARIOS
    return ALL_SCENARIOS


@app.post("/api/generator/generate", response_model=GenerateLogResponse)
async def generate_logs(req: GenerateLogRequest) -> GenerateLogResponse:
    return generate_live_gb200_logs(req)


@app.post("/api/generator/download")
async def download_generated_bundle(
    req: GenerateLogRequest,
    save_to_data: bool = False,
) -> Response:
    gen = generate_live_gb200_logs(req)
    tar_bytes = package_generated_tar_gz(gen.rack_identity, gen.files)
    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe_rack = "".join(c if c.isalnum() or c in "-_" else "_" for c in gen.rack_identity) or "gb200"
    filename = f"gb200_live_{safe_rack}_{ts_slug}.tar.gz"
    if save_to_data:
        storage.save_generated_bundle(filename, tar_bytes)
    return Response(
        content=tar_bytes,
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat_with_ai(req: ChatRequest) -> ChatResponse:
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Pertanyaan tidak boleh kosong.")
    diagnosis = storage.get_diagnosis(req.diagnosis_id) if req.diagnosis_id else None
    return await answer_chatbot(
        question=req.question.strip(),
        diagnosis=diagnosis,
        selected_excerpts=req.selected_excerpts,
        custom_context=req.custom_context,
        history=req.history,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        workers=1,
        timeout_keep_alive=65,
        timeout_graceful_shutdown=30,
        backlog=2048,
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_level=settings.log_level.lower(),
    )
