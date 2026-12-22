# Pulsea API

Backend для регистрации клиентов фитнес-клуба, продажи абонементов и учёта посещений.

## Установка

Нужен Python 3.10 или новее.

```bash
python -m venv .venv
```

Linux / macOS:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Установить зависимости:

```bash
pip install -r requirements.txt
```

## Настройки

`DATABASE_URL` задаёт адрес SQLite. По умолчанию используется `sqlite:///./pulsea.db`.

`CLUB_TIMEZONE` задаёт часовой пояс клуба. По умолчанию `Europe/Moscow`.

Пакет `tzdata` устанавливается вместе с остальными зависимостями. Он нужен на Windows и других системах, где нет системной базы IANA для `zoneinfo`.

Временные метки хранятся в UTC. Срок рассчитывается по календарным датам в часовом поясе клуба: абонемент действует до конца даты покупки плюс количество дней тарифа. `expires_at` хранит исключительную границу срока, то есть начало следующего местного дня, переведённое в UTC. Переходы на летнее и зимнее время учитываются.

## Запуск

```bash
uvicorn app.main:app --reload
```

При первом запуске в базу добавляются три тарифа. Документация API: `http://127.0.0.1:8000/docs`.

## Примеры запросов

Получить тарифы:

```bash
curl http://127.0.0.1:8000/plans
```

Зарегистрировать клиента:

```bash
curl -X POST http://127.0.0.1:8000/clients \
  -H "Content-Type: application/json" \
  -d '{"name":"Анна Иванова","phone":"8 (999) 000-00-01"}'
```

Найти клиента по телефону:

```bash
curl "http://127.0.0.1:8000/clients?phone=%2B7-999-000-00-01"
```

Продать абонемент и отметить посещение:

```bash
curl -X POST http://127.0.0.1:8000/clients/1/memberships \
  -H "Content-Type: application/json" \
  -d '{"plan_id":2}'

curl -X POST http://127.0.0.1:8000/clients/1/visits
```

## Тесты

```bash
pytest -q
```

Тесты обычных запросов используют in-memory SQLite. Проверка параллельных запросов запускается на файловой SQLite.
