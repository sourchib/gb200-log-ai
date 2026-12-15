"""Pydantic schemas for NVIDIA GB200 Log Collector, Generator & AI Triage."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

SeverityLevel = Literal["HIGH", "MEDIUM", "LOW", "INFO"]
CategoryBadge = Literal[
    "ONEKEYLOG",
    "NVIDIA_BUG",
    "NVLINK_FABRIC",
    "PCIE",
    "THERMAL_SDR",
    "BMC_SEL",
    "NVIDIA_XID",
]


class ParsedFileInfo(BaseModel):
    filename: str
    relative_path: str
    size_bytes: int
    detected_type: str
    categories: List[str] = Field(default_factory=list)
    line_count: int = 0
    xid_count: int = 0
    sel_count: int = 0
    sdr_count: int = 0
    snippet: str = ""


class XidEvent(BaseModel):
    xid_type: str = "XID"  # XID or SXID
    code: int
    pci_bdf: str = ""
    gpu_index: Optional[str] = None
    timestamp: str = ""
    subcode: str = ""
    reported_severity: str = ""
    cross_contain: str = ""
    injected: str = ""
    link: Optional[int] = None
    intr_info: str = ""
    error_status: str = ""
    debug_data: List[str] = Field(default_factory=list)
    context: str = ""
    recovery_action_154: str = ""
    source_file: str = ""
    raw_line: str = ""


class Xid144150DecodeResult(BaseModel):
    xid: int
    subcode: str = ""
    link: Optional[int] = None
    intr_info: str = ""
    intr_info_bin: str = ""
    error_status: str = ""
    matched_version: str = ""
    matched_mask: str = ""
    in_operation_action: str = ""
    in_operation_guidance: str = ""
    investigatory_action: str = ""
    investigatory_guidance: str = ""
    severity: str = ""
    reported_severity: str = ""
    hw_sw: str = ""
    local_remote: str = ""
    action_2: str = ""


class PolicyMatchResult(BaseModel):
    priority_order: int
    category: str
    sub_category: str
    job_disruption: str
    matched_xids: List[int] = Field(default_factory=list)
    comments: str = ""
    in_operation_action: str
    in_operation_guidance: str = ""
    investigatory_action: str
    investigatory_guidance: str = ""
    xid_154_override: Optional[str] = None


class SopStep(BaseModel):
    step_number: int
    phase: Literal["IN_OPERATION", "INVESTIGATORY", "VERIFICATION"]
    title: str
    guidance_class: str
    action_detail: str
    related_xids: List[int] = Field(default_factory=list)
    source_rule: str = ""


class SelEvent(BaseModel):
    record_id: str = ""
    timestamp: str = ""
    sensor: str = ""
    event_description: str = ""
    severity: SeverityLevel = "INFO"
    status: str = ""
    source_file: str = ""
    raw_line: str = ""


class SdrReading(BaseModel):
    sensor_name: str
    reading: str
    unit: str = ""
    status: str = "ok"
    threshold_info: str = ""
    severity: SeverityLevel = "INFO"
    source_file: str = ""
    raw_line: str = ""


class RedactionStats(BaseModel):
    redaction_enabled: bool = True
    ipv4_masked: int = 0
    ipv6_masked: int = 0
    mac_masked: int = 0


class DiagnosisResult(BaseModel):
    id: str
    created_at: str
    rack_identity: str
    overall_severity: SeverityLevel
    categories: List[str] = Field(default_factory=list)
    ai_mode: str = "local_fallback"  # gemini_api | local_fallback
    ai_model: str = ""
    catalog_source: str = "xlsx"
    filter_date: Optional[str] = None
    redaction: RedactionStats = Field(default_factory=RedactionStats)
    executive_summary: str
    root_cause_diagnosis: str
    sop_steps: List[SopStep] = Field(default_factory=list)
    policy_matches: List[PolicyMatchResult] = Field(default_factory=list)
    xid_144_150_decodes: List[Xid144150DecodeResult] = Field(default_factory=list)
    xid_events: List[XidEvent] = Field(default_factory=list)
    xid_catalog_details: List[Dict[str, Any]] = Field(default_factory=list)
    sel_events: List[SelEvent] = Field(default_factory=list)
    sdr_readings: List[SdrReading] = Field(default_factory=list)
    bug_report_highlights: List[str] = Field(default_factory=list)
    onekeylog_highlights: List[str] = Field(default_factory=list)
    files: List[ParsedFileInfo] = Field(default_factory=list)
    log_excerpts: List[Dict[str, str]] = Field(default_factory=list)


class DiagnosisHistoryItem(BaseModel):
    id: str
    created_at: str
    rack_identity: str
    overall_severity: SeverityLevel
    categories: List[str] = Field(default_factory=list)
    xid_codes: List[int] = Field(default_factory=list)
    file_count: int = 0
    ai_mode: str = "local_fallback"
    executive_summary_short: str = ""


class GenerateLogRequest(BaseModel):
    rack_identity: str = "CGK3A-RACK04-TRAY02"
    scenario: str = "nvlink5_si_disruption"
    custom_xids: List[int] = Field(default_factory=list)
    include_sel: bool = True
    include_sdr: bool = True
    include_onekeylog: bool = True
    include_nvidia_bug_report: bool = True
    include_xid: bool = True
    disable_redaction: bool = False
    use_gemini_enrichment: bool = False


class GenerateLogResponse(BaseModel):
    generated_at: str
    rack_identity: str
    scenario: str
    scenario_label: str
    files: Dict[str, str]  # filename -> content
    combined_preview: str


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    question: str
    diagnosis_id: Optional[str] = None
    selected_excerpts: List[str] = Field(default_factory=list)
    custom_context: str = ""
    history: List[ChatMessage] = Field(default_factory=list)


class ChatResponse(BaseModel):
    answer: str
    ai_mode: str
    ai_model: str
    referenced_xids: List[int] = Field(default_factory=list)
    timestamp: str


class AIConfigRequest(BaseModel):
    provider: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    qwen_api_key: Optional[str] = None
    qwen_base_url: Optional[str] = None
    qwen_model: Optional[str] = None
    claude_api_key: Optional[str] = None
    claude_model: Optional[str] = None
    clear_override: bool = False


class AIConfigResponse(BaseModel):
    configured: bool
    provider: str
    source: str
    model: str
    masked_key: str
    qwen_configured: bool = False
    qwen_cli_available: bool = False
    qwen_base_url: str = ""
    qwen_model: str = "qwen-plus"
    qwen_masked_key: str = ""
    claude_configured: bool = False
    claude_model: str = "claude-3-5-sonnet-latest"
    claude_masked_key: str = ""
    available_providers: List[str] = Field(default_factory=list)
    available_models: List[str] = Field(default_factory=list)
    available_qwen_models: List[str] = Field(default_factory=list)
    available_claude_models: List[str] = Field(default_factory=list)
