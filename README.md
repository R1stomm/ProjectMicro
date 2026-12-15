# Лабораторная работа №3
## Декомпозиция и проектирование микросервисной системы

**Тема:** микросервисная система бронирования парковочных мест.

> **Связь с лабораторной работой №4.** Документ и OpenAPI-контракты синхронизированы с фактической учебной реализацией ЛР №4. Сохранены пять бизнес-сервисов и их границы. Для учебного стенда используются SQLite, `InMemoryBroker`, HTTPX ASGI Transport и минимальный FastAPI API Gateway. PostgreSQL, MongoDB, Redis, Kafka, Kong и Keycloak не развёрнуты и не должны описываться как работающие компоненты.

## 1. Анализ предметной области

Система предназначена для водителей, которым необходимо находить парковки и свободные места, выбирать интервал, создавать бронь, оплачивать её, продлевать или отменять. После создания бронь получает статус `PENDING_PAYMENT`, а место удерживается на 10 минут. При успешной оплате бронь подтверждается, создаётся разрешение на въезд и сохраняется уведомление. При отказе оплаты бронь отменяется. По истечении удержания бронь получает статус `EXPIRED`; если успешная оплата поступает после истечения или отмены, выполняется возврат.

### 1.1. Акторы и внешние системы

| Актор / система | Роль |
|---|---|
| Водитель | Просматривает парковки и места, создаёт, оплачивает, продлевает и отменяет бронь |
| Администратор / оператор | Администрирование парковочной инфраструктуры — целевая роль, интерфейс не входит в учебный стенд |
| Платёжный провайдер | В учебной реализации имитируется mock-платежом и входящим webhook |
| Провайдер уведомлений | Заменён сохранением уведомления в SQLite; реальная отправка email/SMS/push не выполняется |
| API Gateway | Единственная внешняя точка входа для клиентских запросов |

Аутентификация Keycloak/OIDC не реализована в учебной программе.

### 1.2. Пользовательские сценарии

1. Водитель просматривает список парковок и места выбранной парковки.
2. Водитель выбирает место, автомобиль и интервал парковки.
3. Система проверяет доступность места, допуск автомобиля и отсутствие пересекающихся бронирований.
4. Система создаёт бронь `PENDING_PAYMENT`, рассчитывает стоимость и удерживает место на 10 минут.
5. После webhook `SUCCEEDED` бронь становится `CONFIRMED`, выдаётся разрешение на въезд и создаётся уведомление.
6. При webhook `FAILED` бронь становится `CANCELLED`, выполняются компенсирующие действия.
7. Водитель может продлить подтверждённую бронь, если новый интервал не пересекается с другой бронью.
8. Водитель может отменить бронь.
9. Если оплата не поступила за 10 минут, бронь становится `EXPIRED`; поздняя успешная оплата компенсируется возвратом.

### 1.3. Доменные события

| Событие | Издатель | Обработчики в учебной реализации |
|---|---|---|
| `booking.created` | Booking | Notification |
| `booking.confirmed` | Booking | Access Control, Notification |
| `booking.extended` | Booking | Notification |
| `booking.cancelled` | Booking | Access Control, Payment, Notification |
| `booking.expired` | Booking | Access Control, Payment, Notification |
| `payment.completed` | Payment | Booking, Notification |
| `payment.failed` | Payment | Booking, Notification |
| `payment.refunded` | Payment | Notification |
| `access.granted` | Access Control | Notification |
| `access.revoked` | Access Control | Notification |

События передаются через `InMemoryBroker` — асинхронную очередь и подписчиков в одном процессе. Kafka, постоянное хранение сообщений, DLQ и Transactional Outbox в этой версии не реализованы.

### 1.4. Ограниченные контексты и глоссарий

| Контекст | Сущности и ответственность | Основные термины |
|---|---|---|
| Parking Catalog | Парковка, место, тариф; хранит доступность и цену места | **Парковка** — территория с местами; **Место** — позиция для автомобиля; **Тариф** — цена за час |
| Booking | Бронирование, интервал, статус, удержание, ключи идемпотентности | `PENDING_PAYMENT` — ожидание оплаты; `CONFIRMED` — подтверждена; `CANCELLED` — отменена; `EXPIRED` — удержание истекло |
| Payment | Платёж, внешний идентификатор, статус и возврат | **Webhook** — уведомление о результате оплаты; `REFUNDED` — средства возвращены |
| Access Control | Допуск автомобиля, разрешение на въезд, статус разрешения | **Eligibility** — проверка допуска; **Grant** — разрешение на въезд; `REVOKED` — отозвано |
| Notification | Уведомление, канал, шаблон, payload, статус | Уведомление сохраняется в БД; внешняя доставка в учебной версии не выполняется |

Каждый сервис владеет своей моделью и отдельной SQLite-базой. Прямой доступ одного сервиса к таблицам другого не используется.

## 2. Список и описание сервисов

В системе пять бизнес-сервисов. API Gateway — инфраструктурный компонент и в число бизнес-сервисов не входит.

### 2.1. `parking-catalog-service`
- **Ответственность:** список парковок, список мест и получение карточки места/тарифа.
- **Данные:** парковочные места и тарифы; `data/catalog.sqlite3`.
- **HTTP API:** `GET /api/v1/parking-lots`, `GET /api/v1/parking-lots/{parking_lot_id}/spaces`, `GET /api/v1/spaces/{space_id}`, внутренний `GET /internal/v1/spaces/{space_id}`.
- **Взаимодействия:** вызывается Gateway и Booking; события каталога в текущей реализации не публикуются.

### 2.2. `booking-service`
- **Ответственность:** создание, чтение, продление, отмена и истечение бронирований; проверка пересечений интервалов; удержание на 10 минут.
- **Данные:** бронирования и ключи идемпотентности; `data/booking.sqlite3`.
- **HTTP API:** `POST/GET /api/v1/bookings`, `GET /api/v1/bookings/{booking_id}`, `POST /api/v1/bookings/{booking_id}/extend`, `POST /api/v1/bookings/{booking_id}/cancel`; внутренние `POST /internal/v1/bookings/{booking_id}/confirm`, `POST /internal/v1/bookings/expire-due`, `POST /internal/v1/bookings/{booking_id}/expire`.
- **Синхронные зависимости:** Catalog (место/тариф), Access Control (допуск), Payment (создание платежа).
- **События:** публикует `booking.created`, `booking.confirmed`, `booking.extended`, `booking.cancelled`, `booking.expired`; обрабатывает `payment.completed` и `payment.failed`.

### 2.3. `payment-service`
- **Ответственность:** создание mock-платежа, обработка webhook, проверка суммы/валюты/идентификатора провайдера, возврат средств.
- **Данные:** платежи и статусы; `data/payment.sqlite3`.
- **HTTP API:** внутренние `POST /internal/v1/payments`, `GET /internal/v1/payments/{payment_id}`, `POST /internal/v1/payments/{payment_id}/refund`; webhook `POST /api/v1/webhooks/payment-provider`.
- **События:** публикует `payment.completed`, `payment.failed`, `payment.refunded`; обрабатывает `booking.cancelled` и `booking.expired` для возврата уже успешного платежа.
- **Ограничение:** криптографическая проверка подписи webhook и реальный платёжный провайдер не реализованы.

### 2.4. `access-control-service`
- **Ответственность:** проверка допуска автомобиля, создание, получение и отзыв разрешения на въезд.
- **Данные:** разрешения на въезд; `data/access.sqlite3`.
- **HTTP API:** `GET /internal/v1/vehicles/{vehicle_plate}/eligibility`, `POST /internal/v1/access-grants`, `GET /internal/v1/access-grants/{grant_id}`, `POST /internal/v1/access-grants/{grant_id}/revoke`.
- **События:** публикует `access.granted`, `access.revoked`; обрабатывает `booking.confirmed`, `booking.cancelled`, `booking.expired`.
- **Ограничение:** интеграция с физическим шлагбаумом/ANPR не реализована; проверка допуска демонстрационная.

### 2.5. `notification-service`
- **Ответственность:** формирование и хранение уведомлений по событиям бронирования, оплаты и доступа.
- **Данные:** уведомления; `data/notification.sqlite3`.
- **HTTP API:** внутренние `POST /internal/v1/notifications`, `GET /internal/v1/notifications/{notification_id}`.
- **События:** подписан на события Booking, Payment и Access Control.
- **Ограничение:** внешняя отправка email/SMS/push заменена записью уведомления в SQLite.

## 3. Выбор технологий и профиль реализации

| Компонент | Назначение | Фактическая реализация ЛР №4 |
|---|---|---|
| Python + FastAPI | HTTP API и отдельные сервисные приложения | Реализовано |
| SQLite | Отдельное хранилище каждого сервиса | 5 отдельных файлов SQLite |
| HTTPX ASGI Transport | Синхронные межсервисные REST-вызовы | Реализовано внутри одного процесса |
| `InMemoryBroker` | Асинхронные события и подписчики | Реализовано; заменяет Kafka в учебном стенде |
| API Gateway | Единая внешняя точка входа | Минимальный FastAPI Gateway; Kong не развёрнут |
| Pytest + HTTPX | Unit- и интеграционные тесты | Реализовано |
| Docker Compose | Воспроизводимый запуск | Конфигурация предоставлена |
| Платёжный провайдер | Приём оплаты | Mock URL и тестовый webhook |
| Email/SMS/Push | Доставка уведомлений | Mock: запись уведомления в SQLite |

PostgreSQL, MongoDB, Redis, Apache Kafka, Kong, Keycloak и MinIO рассматривались как возможные production-компоненты, но не входят в фактическую учебную реализацию. Учебный формат использует SQLite, in-memory брокер и упрощённый Gateway.

## 4. Схема взаимодействий

### 4.1. Синхронные взаимодействия

| № | Инициатор → получатель | Тип | Операция | Назначение |
|---:|---|---|---|---|
| 1 | Клиент → Gateway → Catalog | REST | `GET /api/v1/parking-lots` | Просмотр парковок |
| 2 | Клиент → Gateway → Booking | REST | `POST /api/v1/bookings` | Создание брони |
| 3 | Booking → Catalog | REST | `GET /internal/v1/spaces/{space_id}` | Проверка места и получение тарифа |
| 4 | Booking → Access Control | REST | `GET /internal/v1/vehicles/{vehicle_plate}/eligibility` | Проверка допуска автомобиля |
| 5 | Booking → Payment | REST | `POST /internal/v1/payments` | Создание платежа |
| 6 | Gateway → Booking | REST | GET/POST bookings, extend, cancel | Клиентские операции с бронью |

### 4.2. Асинхронные взаимодействия

| Событие | Издатель | Подписчик | Результат |
|---|---|---|---|
| `payment.completed` | Payment | Booking, Notification | Подтверждение брони или компенсационный возврат при поздней оплате; уведомление |
| `payment.failed` | Payment | Booking, Notification | Отмена брони; уведомление |
| `booking.confirmed` | Booking | Access Control, Notification | Выдача разрешения и уведомление |
| `booking.cancelled` | Booking | Access Control, Payment, Notification | Отзыв разрешения, возврат при успешной оплате, уведомление |
| `booking.expired` | Booking | Access Control, Payment, Notification | Отзыв разрешения, возврат при успешной оплате, уведомление |
| `booking.created`, `booking.extended` | Booking | Notification | Уведомление |
| `payment.refunded`, `access.granted`, `access.revoked` | Payment / Access Control | Notification | Уведомление о результате |

### 4.3. Сквозной сценарий: успешное бронирование

1. Клиент получает список парковок/мест через Gateway.
2. Клиент отправляет `POST /api/v1/bookings` с заголовком `Idempotency-Key`.
3. Booking синхронно запрашивает Catalog о месте и тарифе.
4. Booking синхронно запрашивает Access Control о допуске автомобиля.
5. Booking проверяет даты и пересечения, создаёт `PENDING_PAYMENT`, сохраняет `expiresAt` через 10 минут.
6. Booking вызывает Payment и получает `paymentId` и mock `paymentUrl`.
7. Тестовый webhook `SUCCEEDED` поступает в Payment; Payment публикует `payment.completed`.
8. Booking переводит бронь в `CONFIRMED` и публикует `booking.confirmed`.
9. Access Control создаёт разрешение; Notification сохраняет уведомление.

### 4.4. Сценарий сбоя и компенсации

**Отказ оплаты:** webhook `FAILED` → `payment.failed` → Booking переводит бронь в `CANCELLED` → `booking.cancelled` → Access Control отзывает разрешение, если оно уже было создано → Payment проверяет необходимость возврата → Notification сохраняет уведомление.

**Истечение удержания:** фоновая задача Gateway каждые 2 секунды запускает проверку просроченных броней. Booking переводит просроченную `PENDING_PAYMENT` в `EXPIRED` и публикует `booking.expired`. Если успешный webhook приходит после истечения/отмены, Booking не подтверждает бронь, а инициирует возврат через Payment.

Для демонстрации Postman предусмотрен учебный endpoint `POST /api/v1/demo/bookings/{booking_id}/expire`, который принудительно запускает истечение без ожидания 10 минут. Это демонстрационный endpoint, а не пользовательская операция.

## 5. Контракты API и события

В `api/` находятся OpenAPI 3.1 спецификации, сформированные по фактическим FastAPI-приложениям из ЛР №4. `api/api-gateway.yaml` описывает внешний контракт Gateway. Остальные пять YAML-файлов описывают API соответствующих сервисов, включая внутренние операции. Имена параметров и схемы соответствуют коду (например, `booking_id`, `space_id`).

Для повторяемых операций Booking и Payment используется `Idempotency-Key`. Для отмены и продления Booking повторный запрос с тем же ключом возвращает сохранённый результат. Повторный webhook не дублирует уже завершённый переход платежа. Ошибки возвращаются в формате `application/problem+json`.

События имеют конверт: `eventId`, `eventType`, `occurredAt`, `correlationId`, `schemaVersion`, `payload`. Фактические типы событий и подписчики перечислены в разделе 1.3. Брокер хранит историю только в памяти процесса; гарантии Kafka/Outbox/DLQ не заявляются.

## 6. Нефункциональные требования и ограничения

- Клиентский трафик проходит через Gateway; внутренние сервисные приложения не публикуются как отдельные внешние адреса.
- У каждого бизнес-сервиса отдельный SQLite-файл.
- Временные отметки бронирования должны содержать часовой пояс; окончание интервала должно быть позже начала.
- Пересекающиеся бронирования одного места со статусами `PENDING_PAYMENT` и `CONFIRMED` запрещены.
- Ключи идемпотентности обязательны для создания, отмены и продления брони, а также создания платежа.
- HTTP-логи включают метод, путь, статус и длительность; необработанные исключения логируются.
- Учебный стенд не обеспечивает production-уровень отказоустойчивости, аутентификации, подписи webhook и персистентности сообщений.

## 7. Проверка и запуск спецификаций

Проверить YAML можно командой:

```bash
python -m pip install pyyaml
python -c "import yaml, pathlib; [yaml.safe_load(p.read_text(encoding='utf-8')) for p in pathlib.Path('api').glob('*.yaml')]; print('Все YAML-файлы корректны')"
```

Для просмотра OpenAPI можно использовать Swagger Editor или Swagger UI запущенного Gateway: `http://127.0.0.1:8000/docs`.

## 8. Структура проекта

```text
lab3_parking/
├── README.md
├── api/
│   ├── api-gateway.yaml
│   ├── parking-catalog-service.yaml
│   ├── booking-service.yaml
│   ├── payment-service.yaml
│   ├── access-control-service.yaml
│   └── notification-service.yaml
└── docs/
    ├── architecture.drawio
    ├── architecture.png
    ├── sequence-success.png
    └── sequence-failure.png
```

## 9. Связь с лабораторной работой №4

ЛР №4 реализует пять выделенных bounded context: Catalog, Booking, Payment, Access Control и Notification. Сохранены предметная область и ключевые сценарии проектирования, а технологии адаптированы к учебному формату: отдельные SQLite-хранилища, HTTPX ASGI Transport, InMemoryBroker и минимальный Gateway. Реализованы успешное бронирование, отказ оплаты, автоматическое истечение удержания, возврат поздней оплаты, идемпотентность и единая модель ошибок.
