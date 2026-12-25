"""Settings read from the environment or `.env`. Nothing here is ever logged or sent to a model."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .policy.engine import load_policy


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str | None = None
    model_reasoning: str = "claude-sonnet-5-6"
    model_fast: str = "claude-haiku-5-5"
    model_challenger: str | None = None
    llm_max_concurrency: int = 4
    llm_timeout_s: float = 60

    database_url: str = "postgresql+psycopg://understory:understory@localhost:5432/understory"

    region: str = "kodagu"
    regions_dir: Path = Path("regions")
    policy_file: Path = Path("policy/adjudication.v1.yaml")
    worker_concurrency: int = 4
    max_evidence_rounds: int = 3
    farmer_reply_timeout_h: float = 72
    plot_token_budget: int = 120_000
    job_visibility_timeout_s: int = 600
    stac_max_concurrency: int = 16
    imagery_memory_mb: int = 256
    imagery_cache_dir: Path | None = None

    demo_mode: bool = True
    live_run_daily_cap: int = 40
    live_run_per_ip_cap: int = 6
    client_ip_header: str = ""
    visitor_data_hours: float = 24
    max_upload_mb: int = 10
    max_stored_mb: int = 400
    max_plots_per_upload: int = 50
    reviewer_token: SecretStr | None = None
    static_dir: Path = Path("static")

    @property
    def models_enabled(self) -> bool:
        """False puts every agent on its rules-only stand-in; events then say `model: none`."""
        return bool(self.anthropic_api_key and self.anthropic_api_key.get_secret_value())


@lru_cache
def settings() -> Settings:
    return Settings()


@lru_cache
def region_pack(region_id: str) -> dict:
    # The id comes from requests: only a plain folder name may reach the file system.
    if not region_id.replace("_", "").replace("-", "").isalnum():
        raise KeyError(region_id)
    path = settings().regions_dir / region_id / "region.yaml"
    if not path.is_file():
        raise KeyError(region_id)
    pack = yaml.safe_load(path.read_text(encoding="utf-8"))
    pack["_dir"] = str(path.parent)
    return pack


@lru_cache
def policy() -> dict:
    return load_policy(settings().policy_file)
