"""Environment-driven configuration with validation."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator


class Config(BaseModel):
    anthropic_api_key: str

    imap_host: str
    imap_port: int = 993
    imap_user: str
    imap_password: str
    imap_folder: str = "Inbox/fotopasca"
    mail_poll_interval_seconds: int = 60

    fotopasca_dir: Path = Path("./data/fotopasca")
    humanactivity_dir: Path = Path("./data/humanactivity")
    state_dir: Path = Path("./state")

    detect_model: str = "claude-sonnet-4-6"
    human_confidence_threshold: float = Field(default=0.6, ge=0.0, le=1.0)
    detect_poll_interval_seconds: int = 30

    log_level: str = "INFO"

    @field_validator("imap_port", "mail_poll_interval_seconds", "detect_poll_interval_seconds")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("must be > 0")
        return v


def _require(name: str) -> str:
    val = os.getenv(name)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val


def load_config() -> Config:
    load_dotenv()
    cfg = Config(
        anthropic_api_key=_require("ANTHROPIC_API_KEY"),
        imap_host=_require("IMAP_HOST"),
        imap_port=int(os.getenv("IMAP_PORT", "993")),
        imap_user=_require("IMAP_USER"),
        imap_password=_require("IMAP_PASSWORD"),
        imap_folder=os.getenv("IMAP_FOLDER", "Inbox/fotopasca"),
        mail_poll_interval_seconds=int(os.getenv("MAIL_POLL_INTERVAL_SECONDS", "60")),
        fotopasca_dir=Path(os.getenv("FOTOPASCA_DIR", "./data/fotopasca")),
        humanactivity_dir=Path(os.getenv("HUMANACTIVITY_DIR", "./data/humanactivity")),
        state_dir=Path(os.getenv("STATE_DIR", "./state")),
        detect_model=os.getenv("DETECT_MODEL", "claude-sonnet-4-6"),
        human_confidence_threshold=float(os.getenv("HUMAN_CONFIDENCE_THRESHOLD", "0.6")),
        detect_poll_interval_seconds=int(os.getenv("DETECT_POLL_INTERVAL_SECONDS", "30")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
    cfg.fotopasca_dir.mkdir(parents=True, exist_ok=True)
    cfg.humanactivity_dir.mkdir(parents=True, exist_ok=True)
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    return cfg
