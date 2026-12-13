"""Configuration with environment overrides. All limits are illustrative."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_DB = Path(os.environ.get("RET_DB", "data/triage.db"))


class Settings(BaseModel):
    seed: int = 7
    history_days: int = 45
    train_days: int = 30
    approval_count_limit: int = Field(250, description="impacted txns above this need approval")
    approval_usd_limit: float = Field(1_000_000_000.0, description="USD notional limit")
    lookalike_text_sim: float = 0.5
    inferred_code_min_sim: float = 0.2
    min_group_size: int = 5
    llm_enabled: bool = False
    llm_model: str = "claude-opus-5-5"


def load_settings() -> Settings:
    overrides: dict[str, object] = {}
    if v := os.environ.get("RET_APPROVAL_COUNT_LIMIT"):
        overrides["approval_count_limit"] = int(v)
    if v := os.environ.get("RET_APPROVAL_USD_LIMIT"):
        overrides["approval_usd_limit"] = float(v)
    if os.environ.get("RET_LLM") == "1":
        overrides["llm_enabled"] = True
    return Settings(**overrides)
