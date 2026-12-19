# Границы сервисов

| Сервис | Собственная БД | Основные операции |
|---|---|---|
| parking-catalog-service | catalog.sqlite3 | список парковок, список мест, карточка места |
| booking-service | booking.sqlite3 | создание/чтение/отмена брони, защита от пересечения интервалов |
| payment-service | payment.sqlite3 | создание платежа, webhook, возврат |
| access-control-service | access.sqlite3 | eligibility, выдача/получение/отзыв разрешения |
| notification-service | notification.sqlite3 | создание и чтение уведомления |

Клиент видит только Gateway. Внутренние API сервисов вызываются через HTTPX ASGI transport. Каждое приложение и его хранилище изолированы по bounded context.
