from fastapi import FastAPI, Header, Response
from pydantic import BaseModel
import json
from .core import Database, install_error_handler, new_id
app = FastAPI(title="notification-service", version="1.0.0")
db=Database("notification")
db.execute("""CREATE TABLE IF NOT EXISTS notifications(
 id TEXT PRIMARY KEY, customer_id TEXT, channel TEXT, template TEXT, payload TEXT, status TEXT)""")
install_error_handler(app)

class NotificationRequest(BaseModel):
    customerId: str
    channel: str
    template: str
    payload: dict

@app.post("/internal/v1/notifications")
async def create_notification(body: NotificationRequest, response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128)):
    nid=new_id("notification")
    db.execute("INSERT OR IGNORE INTO notifications VALUES(?,?,?,?,?,?)",
        (nid,body.customerId,body.channel,body.template,json.dumps(body.payload,ensure_ascii=False),"QUEUED"))
    response.status_code=202
    return {"id":nid,"status":"QUEUED","channel":body.channel}

@app.get("/internal/v1/notifications/{notification_id}")
async def get_notification(notification_id: str):
    row=db.one("SELECT * FROM notifications WHERE id=?",(notification_id,))
    if not row: raise KeyError(notification_id)
    return {"id":row["id"],"status":row["status"],"channel":row["channel"],
            "customerId":row["customer_id"],"template":row["template"],"payload":json.loads(row["payload"])}

async def notify_booking_event(event):
    p=event["payload"]
    await create_notification(NotificationRequest(
        customerId=p.get("userId","driver-demo"),channel="PUSH",
        template=event["eventType"].upper().replace(".","_"),payload=p),
        response=Response(), idempotency_key=event["eventId"])
