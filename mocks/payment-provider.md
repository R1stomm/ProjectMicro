# Мок платёжного провайдера

Реальный внешний провайдер не подключается. После создания платежа сервис возвращает тестовый `providerPaymentUrl`.
Для демонстрации результата оплаты отправьте webhook в API Gateway:

- Успех: `POST /api/v1/webhooks/payment-provider` с `{"paymentId":"pay-...","status":"SUCCEEDED"}`.
- Отказ: `POST /api/v1/webhooks/payment-provider` с `{"paymentId":"pay-...","status":"FAILED"}`.

Webhook идемпотентен: повторное уведомление не меняет конечный статус платежа.
