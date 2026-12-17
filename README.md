# Конференц-система

Программный комплекс организации научной конференции: сайт, кабинеты организаторов, файлы, автоматизация писем.

Состав: PostgreSQL, Keycloak, backend на FastAPI, MinIO (файлы), n8n (автоматизация), Mailpit (просмотр писем).

## Запуск

```bash
copy .env.example .env      # в Linux/macOS: cp .env.example .env
docker compose up --build
```

Первый запуск скачивает образы, это занимает несколько минут.

| Что | Адрес |
|---|---|
| Сайт | http://localhost:8000 |
| Документация API (Swagger) | http://localhost:8000/docs |
| Keycloak | http://localhost:8081 (`admin` / `admin`) |
| n8n (сценарии, история запусков) | http://localhost:5678 |
| Mailpit (все отправленные письма) | http://localhost:8025 |
| MinIO (консоль файлов) | http://localhost:9001 (`minioadmin` / `minioadmin`) |

## Этап 5: проверка автоматизации

1. **Токен для организатора.** В Keycloak (http://localhost:8081) войдите как `admin`, откройте realm `conference`, Clients, `conference-frontend`, включите «Direct access grants» и сохраните. Затем в PowerShell:

   ```powershell
   (Invoke-RestMethod -Method Post -Uri http://localhost:8081/realms/conference/protocol/openid-connect/token -Body @{client_id="conference-frontend"; grant_type="password"; username="dev-admin"; password="admin"}).access_token
   ```

   Токен вставляется на сайте во вкладке «Кабинет» и в Swagger (кнопка Authorize).
2. **Конференция.** В Swagger выполните `POST /api/conferences` (создатель становится владельцем):
   `{"name": "Тестовая конференция", "start_date": "2030-10-10T09:00:00", "end_date": "2030-10-12T18:00:00", "location": "Пермь", "contact_info": "org@example.com"}`. Запомните `id`.
3. **Регистрация и письмо.** На сайте, вкладка «Регистрация участника» (укажите ID конференции вверху), заполните форму. В Mailpit через несколько секунд появится письмо-подтверждение.
4. **Журнал.** Вкладка «Журнал писем» показывает запись со статусом `sent`.
5. **Сбой и повтор.** Выполните `docker compose stop mailpit`, зарегистрируйте ещё одного участника (другой email). Через несколько секунд в журнале появится `failed`. Запустите `docker compose start mailpit` и нажмите «Повторить»: письмо придёт, статус станет `sent`.
6. **Дубли.** Повторная отправка уже отправленного письма невозможна: кнопки нет, а API ответит ошибкой.
7. **Смена статуса.** В кабинете смените статус участника: ему придёт письмо об изменении.
8. **Напоминания.** В n8n откройте сценарий «Conference reminders (daily)» и нажмите «Execute workflow». Напоминания уходят участникам, у которых срок подачи тезисов наступит в ближайшие 3 дня.

Если n8n не нужен, задайте в `.env` `AUTOMATION_MODE=direct` и перезапустите backend: письма будут отправляться напрямую. Подробнее: `docs/automation/README.md`.

## Тесты

```bash
pip install ".[dev]"
pytest
```

## Миграции

Таблицы создаются автоматически при запуске backend. Папка `migrations/` содержит начальную миграцию Alembic.
