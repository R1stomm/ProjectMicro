# Демонстрация лабораторной работы №4

## Что реально реализовано в учебном стенде
- Пять отдельных FastAPI-приложений: каталог, бронирование, платежи, контроль доступа, уведомления.
- Каждое приложение использует отдельный файл SQLite в `data/`.
- API Gateway — единственная внешняя точка входа; внутренние сервисные приложения вызываются по HTTP через ASGI transport.
- Синхронные HTTP-вызовы: booking → catalog, booking → access-control, booking → payment.
- Асинхронные события: payment.completed/failed, booking.created/confirmed/cancelled, access.granted/revoked.
- InMemoryBroker имитирует Kafka; его история событий доступна в `broker.history`.
- Платёжный провайдер и канал уведомлений замоканы.

## Сценарий A — успешная бронь
1. `POST /api/v1/bookings` с `Idempotency-Key`.
2. Gateway передаёт запрос booking-service.
3. Booking по HTTP запрашивает место у catalog и проверяет допуск в access-control.
4. Booking создаёт `PENDING_PAYMENT`, затем вызывает payment-service.
5. В ответе сохранить `bookingId` и `paymentId`.
6. Отправить webhook `{"providerPaymentId":"mock-"+paymentId,"paymentId":"...","status":"SUCCEEDED","amount":300,"currency":"RUB"}`.
7. Payment публикует `payment.completed`; booking меняет статус на `CONFIRMED`.
8. Событие `booking.confirmed` приводит к созданию access grant и уведомления.

Ожидаемый результат: статус брони `CONFIRMED`, разрешение доступа `ACTIVE`.

## Сценарий B — отказ оплаты и компенсация Saga
1. Создать новое бронирование с другим `Idempotency-Key` и непересекающимся интервалом.
2. Отправить webhook с `status: FAILED` (с теми же обязательными полями `providerPaymentId`, `paymentId`, `amount`, `currency`).
3. Payment публикует `payment.failed`.
4. Booking меняет статус на `CANCELLED` и публикует `booking.cancelled`.
5. Access-control отзывает разрешение, если оно уже было создано; notification записывает сообщение водителю.

Ожидаемый результат: статус брони `CANCELLED`; активное разрешение не выдаётся.

## Запуск и тестирование
- `pip install -r requirements.txt`
- `uvicorn main:gateway --reload`
- Swagger UI: `http://127.0.0.1:8000/docs`
- `pytest -q`

Примечание: InMemoryBroker и платёжный провайдер — моки. Для учебного запуска они заменяют Kafka и внешнюю платёжную систему, сохраняя формат событий и HTTP-контракты.
