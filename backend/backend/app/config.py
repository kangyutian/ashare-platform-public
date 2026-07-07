from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="",
        extra="ignore",
    )

    ashare_database_url: str = "postgresql://ashare:ashare@127.0.0.1:5432/ashare"
    ashare_api_host: str = "127.0.0.1"
    ashare_api_port: int = 8789
    ashare_environment: str = "development"

    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_api_key: str = ""
    deepseek_extraction_model: str = "deepseek-v4-flash"
    deepseek_reasoning_model: str = "deepseek-v4-flash"
    deepseek_max_concurrency: int = 2
    deepseek_daily_budget: float = 10.0
    deepseek_daily_call_limit: int = 500
    deepseek_analysis_batch_size: int = 20

    x_api_base_url: str = "https://api.x.com/2"
    x_bearer_token: str = ""
    x_accounts: str = ""
    x_posts_per_account: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()
