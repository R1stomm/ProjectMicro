# Лабораторная работа №4 — Реализация микросервисов
## Тема: система бронирования парковочных мест

### 1. Цель
Реализовать спроектированную в лабораторной №3 систему и показать синхронные и асинхронные взаимодействия, идемпотентность, единые ошибки и компенсацию при сбоях.

### 2. Выбор стека
- Python 3.11+ и FastAPI — HTTP API и автоматическая OpenAPI-документация.
- SQLite — отдельная БД каждого бизнес-сервиса для учебного стенда.
- HTTPX ASGI transport — синхронные внутренние HTTP-вызовы между приложениями без необходимости поднимать отдельные серверы.
- InMemoryBroker — асинхронный мок Kafka с очередью событий.
- Pytest + HTTPX — unit/integration-проверки.
- Docker Compose — воспроизводимый локальный запуск.

### 3. Реализованные сервисы
1. `parking-catalog-service` — список парковок и места, тариф и доступность.
2. `booking-service` — создание брони, проверка пересечений, идемпотентность, статусы.
3. `payment-service` — создание платежа, обработка webhook, возврат.
4. `access-control-service` — проверка допуска, выдача и отзыв разрешений.
5. `notification-service` — запись отправленных уведомлений (мок канала доставки).

Каждый сервис имеет собственный файл БД: `data/catalog.sqlite3`, `data/booking.sqlite3`, `data/payment.sqlite3`, `data/access.sqlite3`, `data/notification.sqlite3`.

### 4. Реализованные взаимодействия
**Синхронные HTTP-вызовы:**
- Gateway → catalog: `GET /api/v1/parking-lots`.
- Gateway → booking: `POST /api/v1/bookings`.
- booking → catalog: `GET /internal/v1/spaces/{spaceId}`.
- booking → access-control: `GET /internal/v1/vehicles/{vehiclePlate}/eligibility`.
- booking → payment: `POST /internal/v1/payments`.

**Асинхронные события через InMemoryBroker:**
- `payment.completed` и `payment.failed` → booking.
- `booking.confirmed` → access-control и notification.
- `booking.cancelled` → access-control и notification.
- `booking.created` → notification.
- `access.granted` и `access.revoked` → notification.

### 5. Идемпотентность и ошибки
- `POST /api/v1/bookings` требует `Idempotency-Key`; повтор с тем же ключом возвращает сохранённый результат.
- `POST /internal/v1/payments` требует `Idempotency-Key`.
- Повторный webhook не дублирует переход платежа.
- Ошибки валидации и отсутствующих сущностей возвращаются как `application/problem+json`.

### 6. Сага и компенсация
Успешный сценарий: создание брони `PENDING_PAYMENT` → создание платежа → webhook `SUCCEEDED` → `payment.completed` → `CONFIRMED` → выдача разрешения на въезд и уведомление.

Сбой: webhook `FAILED` → `payment.failed` → бронь `CANCELLED` → `booking.cancelled` → отзыв разрешения (если уже выдано) и уведомление. Это компенсирующее действие освобождает бизнес-резервирование места.

### 7. Что работает через моки
- InMemoryBroker заменяет Kafka.
- Платёжный провайдер заменён тестовым webhook.
- Отправка email/SMS/push заменена записью уведомления в SQLite.
- SQLite используется вместо PostgreSQL/MongoDB/Redis из проектной архитектуры.
- Сервисы оформлены как отдельные FastAPI-приложения, но для простоты лабораторного запуска собраны в одном процессе за Gateway; внутренние HTTP-контракты сохраняются.

### 8. Запуск
#### Вариант A — локально
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:gateway --reload
```
Открыть Swagger UI: http://127.0.0.1:8000/docs

#### Вариант B — Docker Compose
```bash
docker compose up --build
```
Открыть http://127.0.0.1:8000/docs

### 9. Тестирование
```bash
pytest -q
```
Набор включает unit- и интеграционные тесты: расчёт стоимости, пересечение интервалов, Gateway, успешную бронь, компенсацию при отказе оплаты, идемпотентность, повторный webhook, скрытие внутренних API и Problem Details. На момент подготовки архива: **12 тестов пройдены**.

### 10. Структура
```text
lab4_parking/
├── main.py
├── services/
│   ├── core.py
│   ├── runtime.py
│   ├── catalog.py
│   ├── booking.py
│   ├── payment.py
│   ├── access.py
│   └── notification.py
├── tests/
├── mocks/
├── postman/
├── docs/
├── requirements.txt
├── Dockerfile
└── docker-compose.yml
```

### 11. Результаты тестирования\nКоманда `pytest -q` завершилась успешно: **12 passed**. YAML OpenAPI и Postman JSON дополнительно проверены на корректность разбора.\n\n## 12. Связь с лабораторной №3
Сохранены пять ограниченных контекстов и имена сервисов, предметная область, сценарий бронирования, проверка допуска автомобиля, платёжный webhook и события Kafka из проекта лабораторной №3. Исходные OpenAPI-спецификации и архитектурные диаграммы находятся в `api/` и `docs/`.

## 13. CI/CD (лабораторная работа №5)

CI/CD настроен через GitHub Actions (`.github/workflows/ci-cd.yml`). Workflow автоматически запускается при push в `main`, Pull Request в `main` и push тега `v*`.

Этапы:
1. Проверка импортируемости пяти модулей бизнес-сервисов.
2. Запуск unit- и интеграционных тестов командой `python -m pytest -q`.
3. Сборка Docker-образа; при push в `main` или тега `v*` — публикация в GitHub Container Registry (GHCR).

Для публикации используется `GITHUB_TOKEN` с правом `packages: write`; токен не хранится в репозитории. Для PR выполняется сборка без публикации. Подробная инструкция и сценарий демонстрации успешного/неуспешного запуска: [`docs/cicd.md`](docs/cicd.md).

Локальная проверка: `python -m pip install -r requirements.txt`, `python -m pytest -q`, `docker build -t parking-booking:local .`.

**Важно:** пять сервисов в текущем проекте являются отдельными FastAPI-приложениями, но работают в одном процессе. Поэтому CI проверяет каждый модуль отдельно, а CD публикует единый образ платформы.
CI/CD pipeline configured with GitHub Actions.
