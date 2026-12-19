from datetime import datetime, timedelta, timezone
import uuid
import pytest

def interval():
    start=datetime.now(timezone.utc)+timedelta(days=10+(uuid.uuid4().int % 10000))
    end=start+timedelta(hours=2)
    return start.isoformat(),end.isoformat()

@pytest.mark.asyncio
async def test_gateway_catalog(client):
    r=await client.get("/api/v1/parking-lots")
    assert r.status_code==200
    assert r.json()["items"][0]["id"]=="lot-01"

@pytest.mark.asyncio
async def test_successful_booking_saga(client):
    start,end=interval()
    r=await client.post("/api/v1/bookings",headers={"Idempotency-Key":str(uuid.uuid4())},
        json={"userId":"test-user","spaceId":"space-101","parkingLotId":"lot-01",
              "vehiclePlate":"A123BC","startsAt":start,"endsAt":end})
    assert r.status_code==201
    data=r.json()
    assert data["status"]=="PENDING_PAYMENT"
    hook=await client.post("/api/v1/webhooks/payment-provider",
        json={"providerPaymentId":"mock-"+data["paymentId"],"paymentId":data["paymentId"],"status":"SUCCEEDED","amount":data["amount"],"currency":"RUB"})
    assert hook.status_code==200
    booking=await client.get(f"/api/v1/bookings/{data['bookingId']}")
    assert booking.json()["status"]=="CONFIRMED"
    from services.core import broker, Database
    assert any(e["eventType"]=="booking.confirmed" for e in broker.history)
    grants=Database("access").all("SELECT * FROM grants WHERE booking_id=?",(data["bookingId"],))
    assert grants and grants[0]["status"]=="ACTIVE"
    notifications=Database("notification").all("SELECT * FROM notifications")
    assert any(n["template"]=="BOOKING_CONFIRMED" for n in notifications)

@pytest.mark.asyncio
async def test_payment_failure_compensates_booking(client):
    start,end=interval()
    r=await client.post("/api/v1/bookings",headers={"Idempotency-Key":str(uuid.uuid4())},
        json={"userId":"test-user","spaceId":"space-101","parkingLotId":"lot-01",
              "vehiclePlate":"B234CD","startsAt":start,"endsAt":end})
    data=r.json()
    hook=await client.post("/api/v1/webhooks/payment-provider",
        json={"providerPaymentId":"mock-"+data["paymentId"],"paymentId":data["paymentId"],"status":"FAILED","amount":data["amount"],"currency":"RUB"})
    assert hook.status_code==200
    booking=await client.get(f"/api/v1/bookings/{data['bookingId']}")
    assert booking.json()["status"]=="CANCELLED"

@pytest.mark.asyncio
async def test_idempotency_key_returns_same_booking(client):
    start,end=interval()
    key=str(uuid.uuid4())
    payload={"userId":"idem-user","spaceId":"space-101","parkingLotId":"lot-01",
             "vehiclePlate":"C345DE","startsAt":start,"endsAt":end}
    first=await client.post("/api/v1/bookings",headers={"Idempotency-Key":key},json=payload)
    second=await client.post("/api/v1/bookings",headers={"Idempotency-Key":key},json=payload)
    assert first.status_code==second.status_code==201
    assert first.json()["bookingId"]==second.json()["bookingId"]


@pytest.mark.asyncio
async def test_duplicate_payment_webhook_is_idempotent(client):
    start,end=interval()
    r=await client.post("/api/v1/bookings",headers={"Idempotency-Key":str(uuid.uuid4())},
        json={"userId":"webhook-user","spaceId":"space-101","parkingLotId":"lot-01",
              "vehiclePlate":"D456EF","startsAt":start,"endsAt":end})
    data=r.json()
    payload={"providerPaymentId":"mock-"+data["paymentId"],"paymentId":data["paymentId"],"status":"SUCCEEDED","amount":data["amount"],"currency":"RUB"}
    first=await client.post("/api/v1/webhooks/payment-provider",json=payload)
    second=await client.post("/api/v1/webhooks/payment-provider",json=payload)
    assert first.json()["duplicate"] is False
    assert second.json()["duplicate"] is True


@pytest.mark.asyncio
async def test_gateway_hides_internal_service_endpoints(client):
    r=await client.get("/internal/v1/spaces/space-101")
    assert r.status_code==404

@pytest.mark.asyncio
async def test_booking_extend_endpoint_is_registered(client):
    from services.booking import app as booking_app
    paths=booking_app.openapi()["paths"]
    assert "/api/v1/bookings/{booking_id}/extend" in paths


@pytest.mark.asyncio
async def test_validation_error_uses_problem_details(client):
    r=await client.post("/api/v1/bookings",json={"spaceId":"space-101"})
    assert r.status_code==422
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["title"]=="Validation Error"
