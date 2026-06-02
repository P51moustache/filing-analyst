from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List


class Settings(BaseSettings):
    """Application settings"""
    # xAI (Grok) API. The API is OpenAI-compatible, so we talk to it with the OpenAI SDK.
    xai_api_key: str
    # Grok model used for analysis. grok-4.3 is the current flagship (strong reasoning /
    # truth-seeking, Live Search), same per-token price as the grok-4.20 variants.
    xai_model: str = "grok-4.3"
    xai_base_url: str = "https://api.x.ai/v1"
    # The SDK auto-retries 429/5xx with exponential backoff up to this many times.
    max_retries: int = 4
    # Token budget for the filing text sent to the model. Kept under Grok's 200k
    # long-context threshold (where per-token price doubles) to control cost. If a
    # filing exceeds this it is trimmed transparently (logged), never silently sliced.
    max_input_tokens: int = 180000
    max_file_size: int = 20971520  # 20MB
    cors_origins: str = "http://localhost:3000"
    upload_dir: str = "./uploads"
    reports_dir: str = "./reports"
    # SQLite file backing the analysis job store. State survives restarts and is pruned
    # by age rather than kept in memory forever.
    db_path: str = "./analyses.db"
    # Analyses older than this (and their uploaded file + Excel report) are pruned on
    # startup so the job store, upload dir, and reports dir do not grow without bound.
    retention_hours: int = 168  # 7 days

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False)

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",")]


settings = Settings()
