"""Внутренние HTTP-вызовы между отдельными FastAPI-приложениями."""
import httpx

def get_apps():
    # Импорт внутри функции предотвращает циклическую зависимость при старте.
    from .catalog import app as catalog_app
    from .booking import app as booking_app
    from .payment import app as payment_app
    from .access import app as access_app
    from .notification import app as notification_app
    return {"catalog":catalog_app,"booking":booking_app,"payment":payment_app,
            "access":access_app,"notification":notification_app}

async def service_request(name: str, method: str, path: str, **kwargs):
    apps=get_apps()
    transport=httpx.ASGITransport(app=apps[name])
    async with httpx.AsyncClient(transport=transport,base_url=f"http://{name}.internal") as client:
        response=await client.request(method,path,**kwargs)
    if response.status_code>=400:
        try:
            body=response.json()
            detail=body.get("detail") or body.get("title") or body
        except Exception:
            detail=response.text
        raise RuntimeError(f"{name} returned {response.status_code}: {detail}")
    return response.json()
