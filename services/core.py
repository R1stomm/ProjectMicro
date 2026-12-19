from __future__ import annotations
import asyncio, json, sqlite3, uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent / "data"
DATA.mkdir(exist_ok=True)

def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"

class Database:
    """Отдельная SQLite-БД для каждого bounded context."""
    def __init__(self, name: str):
        self.path = DATA / f"{name}.sqlite3"
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("""CREATE TABLE IF NOT EXISTS idempotency
            (key TEXT PRIMARY KEY, response TEXT NOT NULL)""")
        self.conn.commit()

    def execute(self, sql: str, params: tuple = ()):
        cur = self.conn.execute(sql, params)
        self.conn.commit()
        return cur

    def one(self, sql: str, params: tuple = ()):
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, params: tuple = ()):
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def idempotent_get(self, key: str):
        row = self.one("SELECT response FROM idempotency WHERE key=?", (key,))
        return json.loads(row["response"]) if row else None

    def idempotent_put(self, key: str, value: dict):
        self.execute("INSERT OR REPLACE INTO idempotency(key,response) VALUES(?,?)",
                     (key, json.dumps(value, ensure_ascii=False)))

class InMemoryBroker:
    """Учебный асинхронный брокер: publish не вызывает бизнес-логику отправителя напрямую."""
    def __init__(self):
        self.subscribers: dict[str, list[Callable[[dict], Awaitable[None]]]] = {}
        self.queue: asyncio.Queue = asyncio.Queue()
        self.started = False
        self.worker = None
        self.history: list[dict] = []

    def subscribe(self, event_type: str, handler):
        self.subscribers.setdefault(event_type, []).append(handler)

    async def publish(self, event_type: str, payload: dict, correlation_id: str | None = None):
        event = {"eventId": str(uuid.uuid4()), "eventType": event_type,
                 "occurredAt": datetime.now(timezone.utc).isoformat(),
                 "correlationId": correlation_id or str(uuid.uuid4()),
                 "schemaVersion": 1, "payload": payload}
        self.history.append(event)
        await self.queue.put(event)
        # Для учебной демонстрации обрабатываем очередь до опустошения.
        await self.drain()
        return event

    async def drain(self):
        while not self.queue.empty():
            event = await self.queue.get()
            for handler in self.subscribers.get(event["eventType"], []):
                await handler(event)
            self.queue.task_done()

broker = InMemoryBroker()

def problem(status: int, title: str, detail: str):
    return JSONResponse(status_code=status, media_type="application/problem+json",
        content={"type":"about:blank","title":title,"status":status,"detail":detail})

def install_error_handler(app: FastapiLike):
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        details = "; ".join(
            f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()
        )
        return problem(422, "Validation Error", details)

    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, exc: ValueError):
        return problem(400, "Bad Request", str(exc))
    @app.exception_handler(RuntimeError)
    async def runtime_error_handler(request: Request, exc: RuntimeError):
        return problem(503, "Service Unavailable", str(exc))

    @app.exception_handler(KeyError)
    async def key_error_handler(request: Request, exc: KeyError):
        return problem(404, "Not Found", f"Resource not found: {exc}")

# Forward annotation alias avoids importing FastAPI app internals.
FastapiLike = FastAPI
