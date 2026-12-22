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

## Запуск

```bash
uvicorn app.main:app --reload
```

По умолчанию SQLite-файл `pulsea.db` создаётся в корне проекта. При первом запуске в базу добавляются три тарифа.

Документация API доступна по адресу `http://127.0.0.1:8000/docs`.

## Примеры запросов

Получить тарифы:

```bash
curl http://127.0.0.1:8000/plans
```

Зарегистрировать клиента:

```bash
curl -X POST http://127.0.0.1:8000/clients \
  -H "Content-Type: application/json" \
  -d '{"name":"Анна Иванова","phone":"+79990000001"}'
```

Найти клиента по телефону:

```bash
curl "http://127.0.0.1:8000/clients?phone=%2B79990000001"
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

Тесты используют отдельную in-memory SQLite базу данных.
