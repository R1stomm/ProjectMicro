from fastapi import FastAPI, Header, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
import httpx

from services.runtime import get_apps
from services.core import broker, install_error_handler
from services import access, notification

apps = get_apps()

gateway = FastAPI(
    title="Parking Booking API Gateway",
    version="1.0.0",
    description=(
        "Единая внешняя точка входа. "
        "Внутренние API сервисов напрямую не публикуются."
    ),
)

install_error_handler(gateway)


# Публичные модели запросов: они также отображаются в Swagger.
class BookingCreate(BaseModel):
    userId: str = "driver-demo"
    spaceId: str
    parkingLotId: str | None = None
    vehiclePlate: str = Field(min_length=4, max_length=12)
    startsAt: str
    endsAt: str


class BookingExtend(BaseModel):
    newEndsAt: str


class PaymentWebhook(BaseModel):
    providerPaymentId: str
    paymentId: str
    status: str
    amount: float = Field(gt=0)
    currency: str


# Подписчики событий учебного брокера.
async def on_booking_confirmed(event):
    payload = event["payload"]
    await access.create_grant(
        access.GrantRequest(
            bookingId=payload["bookingId"],
            vehiclePlate=payload["vehiclePlate"],
            parkingLotId=payload["parkingLotId"],
            validFrom=payload["startsAt"],
            validUntil=payload["endsAt"],
        ),
        idempotency_key=f"grant-{payload['bookingId']}-key",
    )


async def on_booking_cancelled(event):
    await access.on_booking_cancelled(event)


async def on_booking_notification(event):
    await notification.notify_booking_event(event)


def configure_subscribers():
    # Сбрасываем подписчиков при повторной конфигурации в одном процессе.
    broker.subscribers.clear()

    from services.booking import on_payment_completed, on_payment_failed

    broker.subscribe("payment.completed", on_payment_completed)
    broker.subscribe("payment.failed", on_payment_failed)

    broker.subscribe("booking.confirmed", on_booking_confirmed)
    broker.subscribe("booking.cancelled", on_booking_cancelled)

    # Уведомления о жизненном цикле бронирования.
    broker.subscribe("booking.created", on_booking_notification)
    broker.subscribe("booking.confirmed", on_booking_notification)
    broker.subscribe("booking.cancelled", on_booking_notification)
    broker.subscribe("booking.extended", on_booking_notification)

    # Уведомления о платежах и изменении доступа.
    broker.subscribe("payment.completed", on_booking_notification)
    broker.subscribe("payment.failed", on_booking_notification)
    broker.subscribe("access.granted", on_booking_notification)
    broker.subscribe("access.revoked", on_booking_notification)


configure_subscribers()


async def proxy(
    service_name: str,
    path: str,
    method: str = "GET",
    params: dict | None = None,
    payload: dict | None = None,
    headers: dict | None = None,
):
    """Пересылает запрос во внутреннее FastAPI-приложение."""
    target = apps[service_name]

    request_headers = dict(headers or {})
    transport = httpx.ASGITransport(app=target)

    async with httpx.AsyncClient(
        transport=transport,
        base_url=f"http://{service_name}.internal",
    ) as client:
        response = await client.request(
            method=method,
            url="/" + path.lstrip("/"),
            params=params,
            json=payload,
            headers=request_headers,
        )

    # Сохраняем исходный HTTP-статус и тело ответа сервиса.
    try:
        response_body = response.json()
    except ValueError:
        response_body = {"detail": response.text}

    return JSONResponse(
        status_code=response.status_code,
        content=response_body,
        media_type=response.headers.get("content-type", "application/json"),
    )


@gateway.get("/health", tags=["health"])
async def health():
    return {
        "status": "ok",
        "gateway": "kong-mock",
        "services": list(apps.keys()),
    }


# Каталог парковок.
@gateway.get("/api/v1/parking-lots", tags=["parking"])
async def public_parking_lots(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    city: str | None = None,
):
    return await proxy(
        "catalog",
        "api/v1/parking-lots",
        params={"page": page, "size": size, "city": city},
    )


@gateway.get(
    "/api/v1/parking-lots/{parking_lot_id}/spaces",
    tags=["parking"],
)
async def public_spaces(
    parking_lot_id: str,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    type: str | None = None,
):
    return await proxy(
        "catalog",
        f"api/v1/parking-lots/{parking_lot_id}/spaces",
        params={"page": page, "size": size, "type": type},
    )


@gateway.get("/api/v1/spaces/{space_id}", tags=["parking"])
async def public_space(space_id: str):
    return await proxy(
        "catalog",
        f"api/v1/spaces/{space_id}",
    )


# Бронирования.
@gateway.get("/api/v1/bookings", tags=["bookings"])
async def public_bookings_get(
    userId: str = "driver-demo",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    status: str | None = None,
):
    return await proxy(
        "booking",
        "api/v1/bookings",
        params={
            "userId": userId,
            "page": page,
            "size": size,
            "status": status,
        },
    )


@gateway.post(
    "/api/v1/bookings",
    tags=["bookings"],
    status_code=201,
)
async def public_bookings_post(
    body: BookingCreate,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=16,
        max_length=128,
    ),
):
    return await proxy(
        "booking",
        "api/v1/bookings",
        method="POST",
        payload=body.model_dump(exclude_none=True),
        headers={"Idempotency-Key": idempotency_key},
    )


@gateway.get("/api/v1/bookings/{booking_id}", tags=["bookings"])
async def public_booking(booking_id: str):
    return await proxy(
        "booking",
        f"api/v1/bookings/{booking_id}",
    )


@gateway.post(
    "/api/v1/bookings/{booking_id}/extend",
    tags=["bookings"],
)
async def public_extend(
    booking_id: str,
    body: BookingExtend,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=16,
        max_length=128,
    ),
):
    return await proxy(
        "booking",
        f"api/v1/bookings/{booking_id}/extend",
        method="POST",
        payload=body.model_dump(),
        headers={"Idempotency-Key": idempotency_key},
    )


@gateway.post(
    "/api/v1/bookings/{booking_id}/cancel",
    tags=["bookings"],
)
async def public_cancel(
    booking_id: str,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=16,
        max_length=128,
    ),
):
    return await proxy(
        "booking",
        f"api/v1/bookings/{booking_id}/cancel",
        method="POST",
        headers={"Idempotency-Key": idempotency_key},
    )


# Webhook платёжного провайдера.
@gateway.post(
    "/api/v1/webhooks/payment-provider",
    tags=["payments"],
)
async def provider_webhook(body: PaymentWebhook):
    return await proxy(
        "payment",
        "api/v1/webhooks/payment-provider",
        method="POST",
        payload=body.model_dump(),
    )
