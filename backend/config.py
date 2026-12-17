from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки из переменных окружения. Если обязательной нет, приложение не запустится."""

    app_env: str
    app_secret_key: str
    database_url: str
    log_level: str = "INFO"
    keycloak_issuer: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
