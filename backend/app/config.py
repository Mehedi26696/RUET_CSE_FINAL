from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[1] / ".env", extra="ignore")
    city_url: str = "http://host.docker.internal:8080"
    city_key: SecretStr = SecretStr("")
    source_env: str = "local-runner"
    database_url: str = "postgresql+asyncpg://golden:golden-local-only@localhost:5432/golden"
    jwt_secret: SecretStr = SecretStr("")
    admin_email: str = "admin@golden.local"
    admin_password: SecretStr = SecretStr("")
    bcb_email: str = "bcb@golden.local"
    bcb_password: SecretStr = SecretStr("")
    neon_email: str = "neon@golden.local"
    neon_password: SecretStr = SecretStr("")
    cors_origins: list[str] = ["http://localhost:3000"]
    deepseek_api_key: SecretStr = SecretStr("")
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    deepseek_vision_model: str = "deepseek-flash"
    deepseek_vision: bool = True
    model_pricing_per_1m: dict[str, dict[str, float]] = {}
    llm_holidays: list[str] = ["2027-01-01"]  # Chinese public holidays: off-peak prices all day
    usd_to_bdt: float = Field(default=125.25, gt=0, allow_inf_nan=False)
    usd_to_bdt_as_of: str = "2027-01-01"

    @field_validator("model_pricing_per_1m")
    @classmethod
    def positive_prices(cls, value):
        if any(rate < 0 for prices in value.values() for rate in prices.values()):
            raise ValueError("Model prices must be nonnegative")
        return value

    @property
    def checkpoint_url(self):
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://")


@lru_cache
def settings() -> Settings:
    return Settings()
