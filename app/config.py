"""Production configuration & structured logging setup."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings(BaseModel):
    app_name: str = "NVIDIA GB200 Log Collector, Generator & AI Triage"
    app_short_title: str = "NVIDIA GB200 Log Collector & AI Triage"
    app_subtitle: str = (
        "Pengambilan & Analisa Log (onekeylog, nvidia-bug-report, SEL, SDR, XID) & Chatbot AI"
    )
    environment: str = os.getenv("APP_ENV", "production")
    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))
    log_level: str = os.getenv("LOG_LEVEL", "INFO").upper()

    # AI Provider configuration (auto | qwen_api | qwen_cli | gemini)
    ai_provider: str = os.getenv("AI_PROVIDER", "auto").strip().lower()

    # Qwen / Qwen Code configuration (DashScope / OpenAI-compatible / Ollama / vLLM / Qwen CLI)
    qwen_api_key: str = (
        os.getenv("QWEN_API_KEY") or os.getenv("DASHSCOPE_API_KEY") or ""
    ).strip()
    qwen_base_url: str = os.getenv(
        "QWEN_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    ).strip().rstrip("/")
    qwen_model: str = os.getenv("QWEN_MODEL", "qwen-plus").strip()
    qwen_cli_path: str = os.getenv("QWEN_CLI_PATH", "qwen").strip()

    # Claude (Anthropic) API configuration
    claude_api_key: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
    claude_model: str = os.getenv("CLAUDE_MODEL", "claude-3-5-sonnet-latest").strip()

    # Gemini API configuration
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip()
    gemini_timeout_sec: float = float(os.getenv("GEMINI_TIMEOUT_SEC", "20"))
    gemini_triage_timeout_sec: float = float(os.getenv("GEMINI_TRIAGE_TIMEOUT_SEC", "15"))

    # Storage & catalog paths
    data_dir: Path = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))).resolve()
    xid_catalog_path: Path = Path(
        os.getenv("XID_CATALOG_PATH", str(BASE_DIR / "Xid-Catalog.xlsx"))
    ).resolve()

    # Upload & archive extraction limits (DoS / zip-bomb protection)
    max_upload_bytes: int = int(os.getenv("MAX_UPLOAD_MB", "150")) * 1024 * 1024
    max_extracted_bytes: int = int(os.getenv("MAX_EXTRACTED_MB", "500")) * 1024 * 1024
    max_extracted_files: int = int(os.getenv("MAX_EXTRACTED_FILES", "2000"))
    max_archive_depth: int = int(os.getenv("MAX_ARCHIVE_DEPTH", "3"))
    max_text_chars_per_file: int = int(os.getenv("MAX_TEXT_CHARS_PER_FILE", "300000"))

    # Local log collection
    allow_local_collector: bool = (
        os.getenv("ALLOW_LOCAL_COLLECTOR", "true").lower() in {"1", "true", "yes"}
    )
    local_collector_roots_raw: str = os.getenv(
        "LOCAL_COLLECTOR_ROOTS",
        (
            f"{BASE_DIR / 'data'},{tempfile.gettempdir()}"
            if os.name == "nt"
            else f"{BASE_DIR / 'data'},/var/log,/tmp"
        ),
    )

    # CORS
    cors_origins_raw: str = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:8000,http://127.0.0.1:8000",
    )

    default_rack_identity: str = os.getenv(
        "DEFAULT_RACK_IDENTITY", "CGK3A-RACK04-TRAY02"
    )

    @property
    def cors_origins(self) -> List[str]:
        items = [x.strip() for x in self.cors_origins_raw.split(",") if x.strip()]
        return items or ["http://localhost:8000"]

    @property
    def local_collector_roots(self) -> List[Path]:
        roots: List[Path] = []
        for raw in self.local_collector_roots_raw.split(","):
            raw = raw.strip()
            if raw:
                try:
                    roots.append(Path(raw).resolve())
                except Exception:
                    continue
        return roots


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)


class RuntimeAIConfig:
    """In-memory runtime override for AI provider (Qwen API, Qwen CLI, Gemini) configured from UI."""

    def __init__(self) -> None:
        self._override_provider: Optional[str] = None
        self._override_api_key: Optional[str] = None
        self._override_model: Optional[str] = None
        self._override_qwen_api_key: Optional[str] = None
        self._override_qwen_base_url: Optional[str] = None
        self._override_qwen_model: Optional[str] = None
        self._override_claude_api_key: Optional[str] = None
        self._override_claude_model: Optional[str] = None

    def set_config(
        self,
        provider: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        qwen_api_key: Optional[str] = None,
        qwen_base_url: Optional[str] = None,
        qwen_model: Optional[str] = None,
        claude_api_key: Optional[str] = None,
        claude_model: Optional[str] = None,
    ) -> None:
        if provider is not None and provider.strip():
            self._override_provider = provider.strip().lower()
        if api_key is not None:
            cleaned = api_key.strip()
            self._override_api_key = cleaned if cleaned else None
        if model is not None and model.strip():
            self._override_model = model.strip()
        if qwen_api_key is not None:
            cleaned_q = qwen_api_key.strip()
            self._override_qwen_api_key = cleaned_q if cleaned_q else None
        if qwen_base_url is not None and qwen_base_url.strip():
            self._override_qwen_base_url = qwen_base_url.strip().rstrip("/")
        if qwen_model is not None and qwen_model.strip():
            self._override_qwen_model = qwen_model.strip()
        if claude_api_key is not None:
            cleaned_c = claude_api_key.strip()
            self._override_claude_api_key = cleaned_c if cleaned_c else None
        if claude_model is not None and claude_model.strip():
            self._override_claude_model = claude_model.strip()

    def clear_override(self) -> None:
        self._override_provider = None
        self._override_api_key = None
        self._override_model = None
        self._override_qwen_api_key = None
        self._override_qwen_base_url = None
        self._override_qwen_model = None
        self._override_claude_api_key = None
        self._override_claude_model = None

    @property
    def active_provider(self) -> str:
        return self._override_provider or settings.ai_provider

    @property
    def active_api_key(self) -> str:
        return self._override_api_key or settings.gemini_api_key

    @property
    def active_model(self) -> str:
        return self._override_model or settings.gemini_model

    @property
    def active_qwen_api_key(self) -> str:
        return self._override_qwen_api_key or settings.qwen_api_key

    @property
    def active_qwen_base_url(self) -> str:
        return self._override_qwen_base_url or settings.qwen_base_url

    @property
    def active_qwen_model(self) -> str:
        return self._override_qwen_model or settings.qwen_model

    @property
    def active_claude_api_key(self) -> str:
        return self._override_claude_api_key or settings.claude_api_key

    @property
    def active_claude_model(self) -> str:
        return self._override_claude_model or settings.claude_model

    @property
    def source(self) -> str:
        if (
            self._override_provider
            or self._override_api_key
            or self._override_qwen_api_key
            or self._override_claude_api_key
        ):
            return "ui_config"
        if settings.qwen_api_key or settings.gemini_api_key or settings.claude_api_key:
            return "environment"
        return "local_fallback"


runtime_ai_config = RuntimeAIConfig()


def configure_logging() -> logging.Logger:
    """Configure structured production logging."""
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format=(
            '{"ts":"%(asctime)s","level":"%(levelname)s",'
            '"logger":"%(name)s","msg":%(message)r}'
        ),
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )
    logger = logging.getLogger("gb200_triage")
    logger.setLevel(getattr(logging, settings.log_level, logging.INFO))
    return logger


logger = configure_logging()
