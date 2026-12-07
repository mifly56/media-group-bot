from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.api import DEFAULT_UA


class BotSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str  # BotFather 给的 <bot_id>:<secret>
    tg_api_base: str = Field(default="https://api.telegram.org")  # 网关域名根, 直连保持默认
    tg_api_ua: str = Field(default=DEFAULT_UA)
    bot_proxy: str | None = Field(default=None)
    poll_timeout: int = Field(default=50, ge=0, le=50)
    session_ttl: int = Field(default=7200, ge=60)
    max_items: int = Field(default=200, ge=2)
    debug: bool = Field(default=False)

    def model_post_init(self, __context: Any) -> None:
        Path("logs").mkdir(parents=True, exist_ok=True)

    @field_validator("bot_token")
    @classmethod
    def token_format(cls, v: str) -> str:
        v = v.strip()
        if ":" not in v:
            raise ValueError("BOT_TOKEN 格式应为 <bot_id>:<secret>")
        return v

    @field_validator("tg_api_base")
    @classmethod
    def normalize_base(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not v:
            return "https://api.telegram.org"
        if not v.startswith(("http://", "https://")):
            v = f"https://{v}"
        if "/bot" in v:  # 允许粘贴 .../bot<token>/getMe, 自动裁剪
            v = v[: v.index("/bot")]
        return v.rstrip("/")

    @field_validator("bot_proxy", mode="before")
    @classmethod
    def proxy_config(cls, v: str | None = None) -> str | None:
        url = urlparse(v) if v else None
        if not url:
            return None
        if url.hostname is None or url.port is None:
            raise ValueError(f"Invalid proxy url: {v}")
        return v


bs = BotSettings()  # type: ignore
