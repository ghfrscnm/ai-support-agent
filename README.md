# ИИ-агент поддержки — ИИкузница 2026

Агент поддержки для корпоративного магазина: отвечает по базе знаний и каталогу,
доводит до КП и счёта, сложные случаи эскалирует менеджеру.

## Стек
- Python 3.11, FastAPI
- PostgreSQL + pgvector
- OpenRouter (основная + дешёвая LLM)
- bge-m3 (эмбеддинги локально)
- WeasyPrint (PDF)
- Jinja2 + HTMX + Alpine (фронт)

## Запуск локально
1. `cp .env.example .env` — заполнить ключи
2. `docker compose up --build`
3. Приложение: http://localhost:8000

## Каталог Softline

Положите архив материалов или XML-фид в папку `data/`. Импорт читает фид
потоково и заменяет каталог одной транзакцией. Остальные таблицы приложения
не затрагиваются.

```sh
docker compose exec app python -m app.catalog import /data/softline.zip
docker compose exec app python -m app.catalog search "MDaemon Messaging Server"
```

Поиск также доступен в [документации API](http://localhost:8000/docs) через
`GET /catalog/search`, параметры `q` и `limit`.

В [веб-чате](http://localhost:8000/chat) можно назвать продукт («Нужен MDaemon»)
или описать задачу («Нужно защитить почту и файлы на 50 сотрудников»).
Чат уточнит число пользователей или платформы серверов и покажет подходящие
карточки из каталога.

## Передача менеджеру

Задайте `MANAGER_USERNAME` и `MANAGER_PASSWORD` в `.env` и примените миграцию.
Команду можно выполнить повторно.

```sh
docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < migrations/001_escalation_token.sql
docker compose up -d app
```

Панель менеджера доступна по `/manager`, клиентский чат по `/chat`.
Запросите скидку больше 5%, обновите очередь в панели и отправьте ответ.
Он появится в открытом клиентском чате. Для работы с панелью вне локального
компьютера используйте HTTPS.

## Запуск на VPS
1. Установить Docker + Compose
2. Склонировать репозиторий
3. `cp .env.example .env`, заполнить
4. `docker compose up -d --build`
5. Стенд: http://<IP>:8000
