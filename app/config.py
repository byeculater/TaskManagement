from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/taskmanagement"
    api_base_url: str = "http://localhost:8000"

    scheduler_poll_interval_seconds: float = 2.0
    worker_poll_interval_seconds: float = 1.0
    heartbeat_interval_seconds: float = 10.0
    heartbeat_timeout_seconds: float = 30.0
    lease_duration_seconds: float = 30.0

    log_chunk_max_bytes: int = 1_048_576
    log_page_default_bytes: int = 65_536
    log_page_max_bytes: int = 1_048_576
    log_tail_default_lines: int = 100
    log_tail_max_lines: int = 1000

    log_dir: str = "logs"


settings = Settings()
