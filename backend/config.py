"""
Central application configuration loaded from environment variables.
All business policy is in rules/policy.yaml — not here.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Local Open-Source Hugging Face GGUF LLM via llama-cpp-python (no API key required)
    hf_model_id: str = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
    hf_gguf_filename: str = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
    hf_max_new_tokens: int = 600

    # App
    app_env: str = "development"
    log_level: str = "INFO"

    # Database
    database_url: str = "sqlite+aiosqlite:///./invoice_processing.db"

    # File storage
    upload_dir: Path = Path("./uploads")
    max_file_size_mb: int = 25

    # Tesseract
    tesseract_cmd: str = "tesseract"

    # API server
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Policy file location
    policy_file: Path = Path(__file__).parent / "rules" / "policy.yaml"

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"


@lru_cache
def get_settings() -> Settings:
    return Settings()
