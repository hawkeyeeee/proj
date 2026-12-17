# Автоматизация (этап 5)

Система сама отправляет письма и напоминания, ведёт журнал и не шлёт дубли.

## Как это устроено

```
Действие в системе            backend (FastAPI)                 n8n                          Mailpit
(регистрация, смена  ───────► запуск события  ───webhook───►  Check key
статуса тезисов)              (BackgroundTasks)                Check and lock ◄──── POST /api/automation/internal/check-and-lock
                                                               Should process?
                                                               Send email  ──────────────────────────► письмо (SMTP)
                                                               Log sent/failed ───► POST /api/automation/internal/log
```

1. API сохраняет данные и в фоне отправляет событие в webhook n8n. Регистрация не зависит от почты: если n8n недоступен, событие записывается в журнал как `failed`.
2. n8n спрашивает backend «можно ли обрабатывать». Backend проверяет ключ события (защита от дублей), готовит тему и текст письма по шаблону.
3. n8n отправляет письмо. При сбое SMTP он делает до 3 попыток, затем пишет в журнал `failed`.
4. Организатор видит журнал на сайте (вкладка «Журнал писем») и может повторить отправку.

## События

| Событие | Когда | Ключ защиты от дублей |
|---|---|---|
| `registration` | участник зарегистрировался | `reg_{participant_id}` |
| `participant_status` | секретарь сменил статус участника | `pstatus_{participant_id}_{audit_id}` |
| `thesis_status` | комитет сменил статус тезисов (письмо каждому автору с email) | `thesis_{submission_id}_h{history_id}_a{author_id}` |
| `reminder_submission` | срок подачи тезисов наступит в ближайшие 3 дня (авторам и докладчикам без тезисов) | `rem_sub_{participant_id}_{дата срока}` |
| `reminder_conference` | конференция начнётся в ближайшие сутки (всем, кроме отменивших участие) | `rem_start_{participant_id}_{дата начала}` |

Одно и то же событие не отправляется дважды. Упавшее событие повторяется только вручную (кнопка «Повторить»). Процесс, зависший в статусе `processing` дольше 5 минут, можно запустить снова.

## Сценарии n8n (папка `workflows/`)

- `conference-event.json`: приём события, защита от дублей, отправка письма, запись в журнал.
- `conference-reminders.json`: каждый день в 09:00 запрашивает у backend, каким участникам пора напомнить, и отправляет события в первый сценарий. Есть ручной запуск (узел «Run manually»).

При каждом запуске контейнера n8n сценарии и доступ к SMTP (`credentials/smtp.json`) импортируются и включаются автоматически, ничего настраивать вручную не нужно.

## Шаблоны писем (папка `templates/`)

Один файл на событие: `registration.txt`, `participant_status.txt`, `thesis_status.txt`, `reminder_submission.txt`, `reminder_conference.txt`.
Первая строка `Subject: тема`, дальше текст. Подстановки: `$full_name`, `$conference_name`, `$conference_dates`, `$conference_location`, `$contact_info`, `$new_status`, `$old_status`, `$submission_title`, `$comment`, `$deadline`, `$participation_type`.

Конференция может переопределить шаблон и отключить письма в своих настройках (`communication_settings`):

```json
{
  "email_enabled": true,
  "templates": {
    "registration": { "subject": "Добро пожаловать, $full_name", "body": "Ждём вас на «$conference_name»!" }
  }
}
```

## API

| Метод | Путь | Кто |
|---|---|---|
| GET | `/api/conferences/{id}/automation/logs` | ответственный за коммуникации, секретарь, владелец |
| POST | `/api/conferences/{id}/automation/logs/{log_id}/retry` | ответственный за коммуникации, владелец |
| POST | `/api/automation/internal/check-and-lock` | только n8n (ключ `X-API-Key`) |
| POST | `/api/automation/internal/log` | только n8n |
| GET | `/api/automation/internal/reminders` | только n8n |

## Режимы (`AUTOMATION_MODE` в `.env`)

- `n8n`: по умолчанию, письма отправляет n8n.
- `direct`: backend сам делает те же шаги и шлёт письма по SMTP. Удобно, если n8n не нужен или недоступен. Защита от дублей и журнал работают так же.
- `off`: автоматизация выключена (в тестах включена автоматически).

## Что не входит в этап

Разбор входящих писем (чтение почтового ящика по IMAP) не реализован: Mailpit не умеет IMAP, для этого нужен настоящий почтовый ящик.
