"""Конфигурация бота (читает .env без жёсткой зависимости от python-dotenv)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv_file(path: Path) -> None:
    if not path.exists():
        return
    try:
        from dotenv import load_dotenv  # type: ignore
        load_dotenv(path)
        return
    except ImportError:
        pass
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.split("  #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


_load_dotenv_file(Path(__file__).resolve().parent / ".env")


def _parse_int_set(raw: str) -> set[int]:
    out: set[int] = set()
    for part in (raw or "").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return out


@dataclass(frozen=True)
class Settings:
    bot_token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", ""))
    admin_user_ids: set[int] = field(
        default_factory=lambda: _parse_int_set(os.getenv("ADMIN_USER_IDS", ""))
    )
    admin_chat_id: str = field(default_factory=lambda: os.getenv("ADMIN_CHAT_ID", ""))

    # Компания (подставляется в КП и Отчёт агента)
    company_name: str = field(default_factory=lambda: os.getenv("COMPANY_NAME", "ООО «ВЭД-Партнёр»"))
    company_inn: str = field(default_factory=lambda: os.getenv("COMPANY_INN", "7700000000"))
    company_contact: str = field(default_factory=lambda: os.getenv("COMPANY_CONTACT", "@ved_manager"))
    company_tax_mode: str = field(
        default_factory=lambda: os.getenv("COMPANY_TAX_MODE", "OSNO").upper()
    )

    # Тарифы по умолчанию
    default_agent_fee_pct: float = field(
        default_factory=lambda: float(os.getenv("DEFAULT_AGENT_FEE_PCT", "2.5"))
    )
    default_fx_spread_pct: float = field(
        default_factory=lambda: float(os.getenv("DEFAULT_FX_SPREAD_PCT", "1.0"))
    )
    default_subagent_cost_pct: float = field(
        default_factory=lambda: float(os.getenv("DEFAULT_SUBAGENT_COST_PCT", "1.4"))
    )
    default_subagent_spread_pct: float = field(
        default_factory=lambda: float(os.getenv("DEFAULT_SUBAGENT_SPREAD_PCT", "0.3"))
    )
    default_key_rate_pct: float = field(
        default_factory=lambda: float(os.getenv("DEFAULT_KEY_RATE_PCT", "14.0"))
    )
    default_duty_pct: float = field(
        default_factory=lambda: float(os.getenv("DEFAULT_DUTY_PCT", "10.0"))
    )

    # LLM
    llm_provider: str = field(
        default_factory=lambda: os.getenv("LLM_PROVIDER", "none").lower().strip()
    )
    llm_base_url: str = field(
        default_factory=lambda: os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    )
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "gpt-4o-mini"))

    yandex_folder_id: str = field(default_factory=lambda: os.getenv("YANDEX_FOLDER_ID", ""))
    yandex_api_key: str = field(default_factory=lambda: os.getenv("YANDEX_API_KEY", ""))
    yandex_model_uri: str = field(default_factory=lambda: os.getenv("YANDEX_MODEL_URI", ""))

    gigachat_auth_key: str = field(default_factory=lambda: os.getenv("GIGACHAT_AUTH_KEY", ""))
    gigachat_scope: str = field(default_factory=lambda: os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"))
    gigachat_model: str = field(default_factory=lambda: os.getenv("GIGACHAT_MODEL", "GigaChat"))

    # Парсер ссылок на товары (многоуровневая эскалация на базе GitHub-инструментов)
    crawl4ai_url: str = field(default_factory=lambda: os.getenv("CRAWL4AI_URL", "").rstrip("/"))
    crawl4ai_token: str = field(default_factory=lambda: os.getenv("CRAWL4AI_TOKEN", "").strip())
    apify_token: str = field(default_factory=lambda: os.getenv("APIFY_TOKEN", "").strip())
    apify_1688_actor: str = field(default_factory=lambda: os.getenv("APIFY_1688_ACTOR", "buxian_trade~1688-scraper").strip())
    scraper_api_url: str = field(default_factory=lambda: os.getenv("SCRAPER_API_URL", "").strip())
    scraper_api_key: str = field(default_factory=lambda: os.getenv("SCRAPER_API_KEY", "").strip())
    tnved_db_path: str = field(default_factory=lambda: os.getenv("TNVED_DB_PATH", "data/tnved_eec.json").strip())
    link_fetch_timeout_sec: float = field(default_factory=lambda: float(os.getenv("LINK_FETCH_TIMEOUT_SEC", "12")))

    # Vision-распознавание фото/скриншотов карточек (если пусто — использует LLM_BASE_URL/LLM_API_KEY)
    vision_base_url: str = field(default_factory=lambda: os.getenv("VISION_BASE_URL", "").rstrip("/"))
    vision_api_key: str = field(default_factory=lambda: os.getenv("VISION_API_KEY", "").strip())
    vision_model: str = field(default_factory=lambda: os.getenv("VISION_MODEL", "").strip())

    # Supabase (Postgres для Vercel Serverless; если пусто — локальный SQLite)
    supabase_url: str = field(default_factory=lambda: os.getenv("SUPABASE_URL", "").rstrip("/"))
    supabase_service_role_key: str = field(default_factory=lambda: os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip())

    # Vercel Webhook / Setup secrets
    telegram_webhook_secret: str = field(default_factory=lambda: os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip())
    admin_setup_token: str = field(default_factory=lambda: os.getenv("ADMIN_SETUP_TOKEN", "").strip())

    # Хранилище
    db_path: str = field(default_factory=lambda: os.getenv("DB_PATH", "data/ved_agent.db"))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper())

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_user_ids

    @property
    def llm_enabled(self) -> bool:
        if self.llm_provider == "openai_compat":
            return bool(self.llm_api_key or "localhost" in self.llm_base_url or "127.0.0.1" in self.llm_base_url or "ollama" in self.llm_base_url)
        if self.llm_provider == "yandexgpt":
            return bool(self.yandex_folder_id and self.yandex_api_key)
        if self.llm_provider == "gigachat":
            return bool(self.gigachat_auth_key)
        return False


    @property
    def effective_vision_base_url(self) -> str:
        return self.vision_base_url or (self.llm_base_url if self.llm_provider == "openai_compat" else "")

    @property
    def effective_vision_api_key(self) -> str:
        return self.vision_api_key or (self.llm_api_key if self.llm_provider == "openai_compat" else "")

    @property
    def effective_vision_model(self) -> str:
        return self.vision_model or (self.llm_model if self.llm_provider == "openai_compat" else "")


settings = Settings()
