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

## Запуск на VPS
1. Установить Docker + Compose
2. Склонировать репозиторий
3. `cp .env.example .env`, заполнить
4. `docker compose up -d --build`
5. Стенд: http://<IP>:8000
