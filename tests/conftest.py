import os

# Настройки для тестов задаём до импорта приложения.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("APP_SECRET_KEY", "test")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/test")
