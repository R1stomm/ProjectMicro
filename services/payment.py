from fastapi import FastAPI, Header, Response
from pydantic import BaseModel
from .core import Database, install_error_handler, broker, new_id
app=FastAPI(title="payment-service",version="1.0.0")
db=Database("payment")
db.execute("""CREATE TABLE IF NOT EXISTS payments(
 id TEXT PRIMARY KEY, booking_id TEXT UNIQUE, amount REAL, status TEXT, provider_ref TEXT)""")
install_error_handler(app)

class PaymentRequest(BaseModel):
    bookingId: str
    amount: float
    currency: str
    returnUrl: str

def payment_view(row, currency="RUB"):
    return {"id":row["id"],"paymentId":row["id"],"bookingId":row["booking_id"],
            "status":row["status"],"amount":row["amount"],"currency":currency,
            "paymentUrl":f"https://mock-pay.local/{row['id']}",
            "providerPaymentUrl":f"https://mock-pay.local/{row['id']}"}

@app.post("/internal/v1/payments")
async def create_payment(body: PaymentRequest, response: Response,
                         idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128)):
    saved=db.idempotent_get(idempotency_key)
    if saved:
        response.status_code=201
        return saved
    existing=db.one("SELECT * FROM payments WHERE booking_id=?", (body.bookingId,))
    if existing:
        result=payment_view(existing,body.currency)
        db.idempotent_put(idempotency_key,result)
        response.status_code=201
        return result
    pid=new_id("pay")
    db.execute("INSERT INTO payments VALUES(?,?,?,?,?)",(pid,body.bookingId,body.amount,"PENDING","mock-"+pid))
    result=payment_view({"id":pid,"booking_id":body.bookingId,"status":"PENDING","amount":body.amount},body.currency)
    db.idempotent_put(idempotency_key,result)
    response.status_code=201
    return result

@app.get("/internal/v1/payments/{payment_id}")
async def get_payment(payment_id: str):
    row=db.one("SELECT * FROM payments WHERE id=?", (payment_id,))
    if not row: raise KeyError(payment_id)
    return payment_view(row)

class Webhook(BaseModel):
    providerPaymentId: str
    paymentId: str
    status: str
    amount: float
    currency: str

@app.post("/api/v1/webhooks/payment-provider")
async def payment_webhook(body: Webhook):
    if body.status not in ("SUCCEEDED","FAILED"): raise ValueError("status должен быть SUCCEEDED или FAILED")
    row=db.one("SELECT * FROM payments WHERE id=?", (body.paymentId,))
    if not row: raise KeyError(body.paymentId)
    if row["provider_ref"] != body.providerPaymentId:
        raise ValueError("Идентификатор платежа провайдера не совпадает")
    if abs(float(row["amount"])-float(body.amount)) > 0.001 or body.currency != "RUB":
        raise ValueError("Сумма или валюта webhook не совпадает с платежом")
    if row["status"] in ("SUCCEEDED","FAILED"):
        return {"accepted":True,"duplicate":True,"status":row["status"]}
    db.execute("UPDATE payments SET status=? WHERE id=?", (body.status,body.paymentId))
    event_type="payment.completed" if body.status=="SUCCEEDED" else "payment.failed"
    await broker.publish(event_type,{"paymentId":body.paymentId,"bookingId":row["booking_id"],
                                     "amount":row["amount"],"status":body.status})
    return {"accepted":True,"duplicate":False,"status":body.status}

@app.post("/internal/v1/payments/{payment_id}/refund")
async def refund(payment_id: str):
    row=db.one("SELECT * FROM payments WHERE id=?", (payment_id,))
    if not row: raise KeyError(payment_id)
    if row["status"] != "SUCCEEDED": raise ValueError("Возврат возможен только для успешного платежа")
    db.execute("UPDATE payments SET status='REFUNDED' WHERE id=?", (payment_id,))
    refund_id=new_id("refund")
    await broker.publish("payment.refunded",{"paymentId":payment_id,"bookingId":row["booking_id"],"amount":row["amount"]})
    return {"id":refund_id,"paymentId":payment_id,"status":"COMPLETED"}
