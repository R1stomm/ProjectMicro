from fastapi import FastAPI, Header, Response, Query
from pydantic import BaseModel
from pydantic import BaseModel, Field
from datetime import datetime, timezone, timedelta
from .core import Database, install_error_handler, broker, new_id
from .runtime import service_request
app=FastAPI(title="booking-service",version="1.0.0")
db=Database("booking")
db.execute("""CREATE TABLE IF NOT EXISTS bookings(
 id TEXT PRIMARY KEY, user_id TEXT, space_id TEXT, parking_lot_id TEXT, vehicle_plate TEXT,
 starts_at TEXT, ends_at TEXT, status TEXT, payment_id TEXT, amount REAL)""")
install_error_handler(app)

class BookingRequest(BaseModel):
    userId: str = "driver-demo"
    spaceId: str
    parkingLotId: str | None = None
    vehiclePlate: str
    startsAt: str
    endsAt: str

def calculate_amount(hourly_rate: float, start: datetime, end: datetime) -> float:
    if end <= start:
        raise ValueError("Окончание должно быть позже начала")
    hours=max((end-start).total_seconds()/3600,1)
    return round(hours*hourly_rate,2)

def intervals_overlap(start: datetime, end: datetime, existing_start: datetime, existing_end: datetime) -> bool:
    return start < existing_end and end > existing_start

async def on_payment_completed(event):
    p=event["payload"]
    row=db.one("SELECT * FROM bookings WHERE id=?", (p["bookingId"],))
    if not row or row["status"] != "PENDING_PAYMENT": return
    db.execute("UPDATE bookings SET status='CONFIRMED' WHERE id=?", (p["bookingId"],))
    await broker.publish("booking.confirmed", {"bookingId":p["bookingId"],"userId":row["user_id"],
        "vehiclePlate":row["vehicle_plate"],"parkingLotId":row["parking_lot_id"],
        "startsAt":row["starts_at"],"endsAt":row["ends_at"]})

async def on_payment_failed(event):
    p=event["payload"]
    row=db.one("SELECT * FROM bookings WHERE id=?", (p["bookingId"],))
    if not row or row["status"] != "PENDING_PAYMENT": return
    db.execute("UPDATE bookings SET status='CANCELLED' WHERE id=?", (p["bookingId"],))
    await broker.publish("booking.cancelled", {"bookingId":p["bookingId"],"userId":row["user_id"],
        "reason":"PAYMENT_FAILED"})

@app.post("/api/v1/bookings")
async def create_booking(body: BookingRequest, response: Response, idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128)):
    saved=db.idempotent_get(idempotency_key)
    if saved:
        response.status_code=201
        return saved
    space=await service_request("catalog","GET",f"/internal/v1/spaces/{body.spaceId}")
    if not space["available"]: raise ValueError("Место недоступно")
    parking_lot_id=body.parkingLotId or space["parkingLotId"]
    eligibility=await service_request("access","GET",
        f"/internal/v1/vehicles/{body.vehiclePlate}/eligibility",
        params={"parkingLotId":parking_lot_id})
    if not eligibility["eligible"]: raise ValueError("Автомобиль не допущен на парковку")
    start=datetime.fromisoformat(body.startsAt.replace("Z","+00:00"))
    end=datetime.fromisoformat(body.endsAt.replace("Z","+00:00"))
    if end <= start: raise ValueError("Окончание должно быть позже начала")
    # Guard against overlapping active bookings for the same space.
    for existing in db.all("SELECT * FROM bookings WHERE space_id=? AND status IN ('PENDING_PAYMENT','CONFIRMED')",(body.spaceId,)):
        es=datetime.fromisoformat(existing["starts_at"].replace("Z","+00:00"))
        ee=datetime.fromisoformat(existing["ends_at"].replace("Z","+00:00"))
        if intervals_overlap(start,end,es,ee): raise ValueError("Место уже забронировано на этот интервал")
    amount=calculate_amount(space["hourlyRate"],start,end)
    bid=new_id("booking")
    db.execute("INSERT INTO bookings VALUES(?,?,?,?,?,?,?,?,?,?)",
        (bid,body.userId,body.spaceId,parking_lot_id,body.vehiclePlate,body.startsAt,body.endsAt,"PENDING_PAYMENT",None,amount))
    payment=await service_request("payment","POST","/internal/v1/payments",
        json={"bookingId":bid,"amount":amount,"currency":"RUB","returnUrl":f"https://app.parking.local/bookings/{bid}"},
        headers={"Idempotency-Key":f"payment-{idempotency_key}"})
    db.execute("UPDATE bookings SET payment_id=? WHERE id=?",(payment["paymentId"],bid))
    response.status_code=201
    result={"id":bid,"bookingId":bid,"spaceId":body.spaceId,"vehiclePlate":body.vehiclePlate,
            "status":"PENDING_PAYMENT","amount":amount,"currency":"RUB","startsAt":body.startsAt,
            "endsAt":body.endsAt,"expiresAt":(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat(),
            "paymentId":payment["paymentId"],"paymentUrl":payment["paymentUrl"]}
    db.idempotent_put(idempotency_key,result)
    await broker.publish("booking.created",{"bookingId":bid,"userId":body.userId})
    return result

@app.get("/api/v1/bookings")
async def list_bookings(userId: str = "driver-demo", page: int = Query(1,ge=1),
                        size: int = Query(20,ge=1,le=100), status: str | None = None):
    rows=db.all("SELECT * FROM bookings WHERE user_id=?",(userId,))
    if status:
        rows=[r for r in rows if r["status"]==status]
    items=[{"id":r["id"],"spaceId":r["space_id"],"vehiclePlate":r["vehicle_plate"],
            "status":r["status"],"amount":r["amount"],"currency":"RUB",
            "startsAt":r["starts_at"],"endsAt":r["ends_at"]} for r in rows]
    return {"items":items[(page-1)*size:page*size],"page":page,"size":size,"total":len(items)}

@app.get("/api/v1/bookings/{booking_id}")
async def get_booking(booking_id: str):
    row=db.one("SELECT * FROM bookings WHERE id=?",(booking_id,))
    if not row: raise KeyError(booking_id)
    return {"id":row["id"],"spaceId":row["space_id"],"vehiclePlate":row["vehicle_plate"],
            "status":row["status"],"amount":row["amount"],"currency":"RUB",
            "startsAt":row["starts_at"],"endsAt":row["ends_at"],"paymentId":row["payment_id"]}

class ExtendRequest(BaseModel):
    newEndsAt: str

@app.post("/api/v1/bookings/{booking_id}/extend")
async def extend_booking(booking_id: str, body: ExtendRequest,
                        idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128)):
    row=db.one("SELECT * FROM bookings WHERE id=?",(booking_id,))
    if not row: raise KeyError(booking_id)
    if row["status"] != "CONFIRMED": raise ValueError("Продлить можно только подтверждённую бронь")
    old_end=datetime.fromisoformat(row["ends_at"].replace("Z","+00:00"))
    new_end=datetime.fromisoformat(body.newEndsAt.replace("Z","+00:00"))
    if new_end <= old_end: raise ValueError("Новое окончание должно быть позже текущего")
    for existing in db.all("SELECT * FROM bookings WHERE space_id=? AND id<>? AND status IN ('PENDING_PAYMENT','CONFIRMED')",
                            (row["space_id"],booking_id)):
        es=datetime.fromisoformat(existing["starts_at"].replace("Z","+00:00"))
        ee=datetime.fromisoformat(existing["ends_at"].replace("Z","+00:00"))
        if intervals_overlap(old_end,new_end,es,ee):
            raise ValueError("Следующий интервал занят")
    db.execute("UPDATE bookings SET ends_at=? WHERE id=?",(body.newEndsAt,booking_id))
    await broker.publish("booking.extended",{"bookingId":booking_id,"userId":row["user_id"],"newEndsAt":body.newEndsAt})
    return await get_booking(booking_id)

@app.post("/api/v1/bookings/{booking_id}/cancel")
async def cancel_booking(booking_id: str, idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128)):
    row=db.one("SELECT * FROM bookings WHERE id=?",(booking_id,))
    if not row: raise KeyError(booking_id)
    if row["status"] not in ("PENDING_PAYMENT","CONFIRMED"): raise ValueError("Бронь нельзя отменить в текущем статусе")
    db.execute("UPDATE bookings SET status='CANCELLED' WHERE id=?",(booking_id,))
    await broker.publish("booking.cancelled",{"bookingId":booking_id,"userId":row["user_id"],"reason":"USER_CANCELLED"})
    return await get_booking(booking_id)

@app.post("/internal/v1/bookings/{booking_id}/confirm")
async def confirm_booking(booking_id: str, correlation_id: str = Header(..., alias="X-Correlation-Id")):
    row=db.one("SELECT * FROM bookings WHERE id=?",(booking_id,))
    if not row: raise KeyError(booking_id)
    await on_payment_completed({"payload":{"bookingId":booking_id},"correlationId":correlation_id})
    return {"bookingId":booking_id,"status":"CONFIRMED"}
