from main import gateway


def test_gateway_documents_booking_request_body_and_idempotency_header():
    schema = gateway.openapi()
    operation = schema["paths"]["/api/v1/bookings"]["post"]
    assert "requestBody" in operation
    params = operation["parameters"]
    assert any(p["name"] == "Idempotency-Key" and p["in"] == "header" for p in params)


def test_gateway_documents_payment_webhook_request_body():
    schema = gateway.openapi()
    operation = schema["paths"]["/api/v1/webhooks/payment-provider"]["post"]
    assert "requestBody" in operation


def test_gateway_documents_extend_and_cancel_inputs():
    schema = gateway.openapi()
    extend = schema["paths"]["/api/v1/bookings/{booking_id}/extend"]["post"]
    cancel = schema["paths"]["/api/v1/bookings/{booking_id}/cancel"]["post"]
    assert "requestBody" in extend
    assert any(p["name"] == "Idempotency-Key" for p in extend["parameters"])
    assert any(p["name"] == "Idempotency-Key" for p in cancel["parameters"])
