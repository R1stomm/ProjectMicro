from fastapi import FastAPI, Query
from .core import Database, install_error_handler
app = FastAPI(title="parking-catalog-service", version="1.0.0")
db = Database("catalog")
db.execute("""CREATE TABLE IF NOT EXISTS spaces(
 id TEXT PRIMARY KEY, parking_lot_id TEXT, name TEXT, hourly_rate REAL, available INTEGER)""")
if not db.one("SELECT id FROM spaces WHERE id='space-101'"):
    db.execute("INSERT INTO spaces VALUES(?,?,?,?,?)", ("space-101","lot-01","A-101",150.0,1))
install_error_handler(app)
LOT={"id":"lot-01","name":"Центральная парковка","address":"ул. Центральная, 10","totalSpaces":1}

def map_space(row):
    return {"id":row["id"],"spaceId":row["id"],"zoneId":"zone-01",
            "number":row["name"],"type":"STANDARD","hourlyPrice":row["hourly_rate"],
            "hourlyRate":row["hourly_rate"],"currency":"RUB","active":bool(row["available"]),
            "available":bool(row["available"]),"parkingLotId":row["parking_lot_id"]}

@app.get("/api/v1/parking-lots")
async def parking_lots(page: int = Query(1,ge=1), size: int = Query(20,ge=1,le=100), city: str | None = None):
    return {"items":[LOT],"page":page,"size":size,"total":1}

@app.get("/api/v1/parking-lots/{parking_lot_id}/spaces")
async def spaces(parking_lot_id: str, page: int = Query(1,ge=1), size: int = Query(20,ge=1,le=100), type: str | None = None):
    rows=db.all("SELECT * FROM spaces WHERE parking_lot_id=?",(parking_lot_id,))
    items=[map_space(r) for r in rows if type is None or map_space(r)["type"]==type]
    return {"items":items[(page-1)*size:page*size],"page":page,"size":size,"total":len(items)}

@app.get("/api/v1/spaces/{space_id}")
async def get_space(space_id: str):
    row=db.one("SELECT * FROM spaces WHERE id=?",(space_id,))
    if not row: raise KeyError(space_id)
    return map_space(row)

@app.get("/internal/v1/spaces/{space_id}")
async def internal_space(space_id: str):
    row=db.one("SELECT * FROM spaces WHERE id=?",(space_id,))
    if not row: raise KeyError(space_id)
    mapped=map_space(row)
    if not mapped["available"]: raise ValueError("Парковочное место недоступно")
    return mapped
