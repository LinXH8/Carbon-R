"""Settings, read from the environment.

Deliberately tolerant of missing configuration: a partly configured checkout should boot
and report what it is missing (see /health) rather than crash on import. That keeps the
setup path debuggable for someone who has cloned the repo and not yet filled in .env.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = ""

    openai_api_key: str = ""
    # No default. The model id must come from the account that will be billed for it;
    # `scripts/list_models.py` prints the real list. See CLAUDE.md on unverified values.
    openai_model: str = ""
    # Same rule: no default. Embeddings from different models are not comparable, so this
    # value is stored on every chunk and every search filters on it (tools/methodology.py).
    openai_embedding_model: str = ""

    # Singapore GST, as a fraction. Verified from IRAS's own e-Tax guide (9% effective
    # 1 Jan 2024) — see docs/SOURCES.md §4. Config rather than a literal so the generator and
    # the extraction sanity check cannot drift apart; re-check if IRAS ever changes it.
    gst_rate: float = 0.09

    # Rate limits (carbon_r.ratelimit). 0 turns a limit off. The defaults are a guard against
    # a public deployment spending someone else's API budget, not a measured capacity.
    rate_limit_per_minute: int = 10
    daily_model_call_cap: int = 500
    # Proxies in front of the app whose X-Forwarded-For entry can be trusted: 1 behind a
    # platform's load balancer, 0 when reached directly.
    trusted_proxy_hops: int = 1
    # Logs, for each limited request, how many X-Forwarded-For entries arrived and the key built
    # from them, addresses masked. For finding the right hop count behind a platform proxy.
    rate_limit_debug: bool = False

    # Optional tracing (carbon_r.tracing). All three must be set, and the `tracing` extra
    # installed, for it to turn on. Content (inputs and outputs) is withheld unless
    # LANGFUSE_CAPTURE_CONTENT is true: a trace is a copy held by a third party.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    # Langfuse's docs now call this LANGFUSE_BASE_URL; either name works.
    langfuse_host: str = Field(
        "", validation_alias=AliasChoices("langfuse_host", "LANGFUSE_HOST", "LANGFUSE_BASE_URL")
    )
    # Names the deployment in every trace ("production", "development") so a test run does not
    # pollute the production dashboards. Left empty, Langfuse files traces under "default".
    langfuse_environment: str = ""
    langfuse_capture_content: bool = False

    @property
    def langfuse_configured(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key and self.langfuse_host)

    @property
    def database_configured(self) -> bool:
        """True only for a usable URL — the .env template ships a <PASSWORD> placeholder."""
        return bool(self.database_url) and "<PASSWORD>" not in self.database_url

    @property
    def llm_configured(self) -> bool:
        return bool(self.openai_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
