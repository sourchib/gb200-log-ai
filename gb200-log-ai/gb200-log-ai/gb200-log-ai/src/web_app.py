from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from src.database import (
    add_reply,
    create_thread,
    get_diagnosis,
    get_thread_detail,
    init_db,
    list_diagnoses,
    list_threads,
    update_thread_status,
)
from src.main import process_single_archive

app = FastAPI(title="GB200 AI Log Diagnostics & Engineering Forum")

WEBAPP_DIR = Path("webapp")
INCOMING_DIR = Path("incoming")
OUTPUTS_DIR = Path("outputs")


class ThreadCreatePayload(BaseModel):
    title: str
    category: str = "GENERAL"
    author: str = "Engineer"
    body: str
    diagnosis_id: int | None = None


class ReplyCreatePayload(BaseModel):
    author: str = "Engineer"
    role_tag: str = "L1 On-Site"
    body: str


class StatusUpdatePayload(BaseModel):
    status: str


@app.on_event("startup")
def startup_event() -> None:
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    init_db()


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_file = WEBAPP_DIR / "index.html"
    return HTMLResponse(content=html_file.read_text(encoding="utf-8"))


@app.post("/api/diagnose/upload")
async def upload_and_diagnose(
    files: list[UploadFile] = File(...),
    rack_node: str = Form(""),
    no_redact: bool = Form(False),
    auto_post_forum: bool = Form(False),
    author: str = Form("NOC / L1 Engineer"),
) -> dict:
    results = []
    for f in files:
        filename = Path(f.filename or "upload.tar.gz").name
        if not filename.endswith(".tar.gz"):
            raise HTTPException(status_code=400, detail=f"File {filename} harus berformat .tar.gz")

        dest = INCOMING_DIR / filename
        with dest.open("wb") as out_f:
            shutil.copyfileobj(f.file, out_f)

        report, diag_id = process_single_archive(
            archive_path=dest,
            out_dir=OUTPUTS_DIR,
            no_redact=no_redact,
            rack_node=rack_node,
            persist_db=True,
        )
        rep_dict = report.model_dump()
        rep_dict["id"] = diag_id
        rep_dict["rack_node"] = rack_node

        thread_id = None
        if auto_post_forum and diag_id is not None:
            title = f"[{report.severity}] {filename} ({rack_node or 'GB200'}) - {report.primary_subsystem}"
            body = (
                f"**Ringkasan Eksekutif:**\n{report.executive_summary}\n\n"
                f"**Dugaan Root Cause:**\n{report.root_cause_hypothesis}\n\n"
                f"**Catatan Eskalasi L2:**\n{report.l2_escalation_notes}"
            )
            thread_id = create_thread(
                title=title,
                category=report.primary_subsystem,
                author=author,
                body=body,
                diagnosis_id=diag_id,
            )
        rep_dict["forum_thread_id"] = thread_id
        results.append(rep_dict)

    return {"count": len(results), "diagnoses": results}


@app.post("/api/diagnose/sample")
def run_sample_diagnosis() -> dict:
    sample = Path("samples/sample-gb200-diag.tar.gz")
    if not sample.exists():
        raise HTTPException(status_code=404, detail="Sample archive tidak ditemukan.")
    report, diag_id = process_single_archive(
        archive_path=sample,
        out_dir=OUTPUTS_DIR,
        rack_node="CGK3A-RACK01-TRAY01 (Sample)",
        persist_db=True,
    )
    rep_dict = report.model_dump()
    rep_dict["id"] = diag_id
    rep_dict["rack_node"] = "CGK3A-RACK01-TRAY01 (Sample)"
    return {"diagnosis": rep_dict}


@app.get("/api/diagnoses")
def api_list_diagnoses() -> dict:
    return {"items": list_diagnoses(limit=50)}


@app.get("/api/diagnoses/{diag_id}")
def api_get_diagnosis(diag_id: int) -> dict:
    item = get_diagnosis(diag_id)
    if not item:
        raise HTTPException(status_code=404, detail="Diagnosis tidak ditemukan")
    return item


@app.get("/api/forum/threads")
def api_list_threads(category: str = "ALL", search: str = "") -> dict:
    return {"items": list_threads(category=category, search=search)}


@app.get("/api/forum/threads/{thread_id}")
def api_get_thread(thread_id: int) -> dict:
    item = get_thread_detail(thread_id)
    if not item:
        raise HTTPException(status_code=404, detail="Thread forum tidak ditemukan")
    return item


@app.post("/api/forum/threads")
def api_create_thread(payload: ThreadCreatePayload) -> dict:
    if not payload.title.strip() or not payload.body.strip():
        raise HTTPException(status_code=400, detail="Judul dan isi diskusi wajib diisi")
    tid = create_thread(
        title=payload.title.strip(),
        category=payload.category,
        author=payload.author.strip() or "Engineer",
        body=payload.body.strip(),
        diagnosis_id=payload.diagnosis_id,
    )
    return {"id": tid}


@app.post("/api/forum/threads/{thread_id}/replies")
def api_add_reply(thread_id: int, payload: ReplyCreatePayload) -> dict:
    if not payload.body.strip():
        raise HTTPException(status_code=400, detail="Isi balasan tidak boleh kosong")
    rid = add_reply(
        thread_id=thread_id,
        author=payload.author.strip() or "Engineer",
        role_tag=payload.role_tag,
        body=payload.body.strip(),
    )
    return {"id": rid}


@app.patch("/api/forum/threads/{thread_id}/status")
def api_update_status(thread_id: int, payload: StatusUpdatePayload) -> dict:
    if payload.status not in {"OPEN", "ESCALATED_L2", "RESOLVED"}:
        raise HTTPException(status_code=400, detail="Status tidak valid")
    update_thread_status(thread_id, payload.status)
    return {"ok": True}
