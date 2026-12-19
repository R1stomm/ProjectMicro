from fastapi import FastAPI, Header, Response
from pydantic import BaseModel
from .core import Database, install_error_handler, broker, new_id
app = FastAPI(title="access-control-service", version="1.0.0")
db = Database("access")
db.execute("""CREATE TABLE IF NOT EXISTS grants(
 id TEXT PRIMARY KEY, booking_id TEXT UNIQUE, vehicle_plate TEXT, parking_lot_id TEXT,
 status TEXT, starts_at TEXT, ends_at TEXT)""")
install_error_handler(app)

class GrantRequest(BaseModel):
    bookingId: str
    vehiclePlate: str
    parkingLotId: str
    validFrom: str
    validUntil: str

@app.get("/internal/v1/vehicles/{vehicle_plate}/eligibility")
async def eligibility(vehicle_plate: str, parkingLotId: str):
    if len(vehicle_plate) < 4: raise ValueError("Некорректный госномер")
    return {"vehiclePlate":vehicle_plate,"parkingLotId":parkingLotId,"eligible":True,"reason":None}

@app.post("/internal/v1/access-grants")
async def create_grant(body: GrantRequest, response: Response = None, idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128)):
    existing = db.one("SELECT * FROM grants WHERE booking_id=?", (body.bookingId,))
    if existing:
        if response is not None: response.status_code=201
        return {"id":existing["id"],"bookingId":existing["booking_id"],"vehiclePlate":existing["vehicle_plate"],"status":existing["status"],"validFrom":existing["starts_at"],"validUntil":existing["ends_at"]}
    grant_id = new_id("grant")
    db.execute("INSERT INTO grants VALUES(?,?,?,?,?,?,?)",
        (grant_id,body.bookingId,body.vehiclePlate,body.parkingLotId,"ACTIVE",body.validFrom,body.validUntil))
    result = {"id":grant_id,"grantId":grant_id,"bookingId":body.bookingId,"vehiclePlate":body.vehiclePlate,
              "status":"ACTIVE","validFrom":body.validFrom,"validUntil":body.validUntil}
    if response is not None: response.status_code=201
    await broker.publish("access.granted", result)
    return result

@app.get("/internal/v1/access-grants/{grant_id}")
async def get_grant(grant_id: str):
    row=db.one("SELECT * FROM grants WHERE id=?", (grant_id,))
    if not row: raise KeyError(grant_id)
    return {"id":row["id"],"bookingId":row["booking_id"],"vehiclePlate":row["vehicle_plate"],"status":row["status"],"validFrom":row["starts_at"],"validUntil":row["ends_at"]}

@app.post("/internal/v1/access-grants/{grant_id}/revoke")
async def revoke(grant_id: str, correlation_id: str = Header(..., alias="X-Correlation-Id")):
    row=db.one("SELECT * FROM grants WHERE id=?", (grant_id,))
    if not row: raise KeyError(grant_id)
    db.execute("UPDATE grants SET status='REVOKED' WHERE id=?", (grant_id,))
    result={"id":grant_id,"grantId":grant_id,"bookingId":row["booking_id"],
            "vehiclePlate":row["vehicle_plate"],"status":"REVOKED",
            "validFrom":row["starts_at"],"validUntil":row["ends_at"]}
    await broker.publish("access.revoked", result, correlation_id=correlation_id)
    return result

async def on_booking_cancelled(event):
    booking_id=event["payload"]["bookingId"]
    row=db.one("SELECT id FROM grants WHERE booking_id=?", (booking_id,))
    if row:
        await revoke(row["id"], correlation_id=event.get("correlationId") or new_id("corr"))
