import pytest
import pytest_asyncio
import httpx
from main import gateway

@pytest_asyncio.fixture
async def client():
    transport=httpx.ASGITransport(app=gateway)
    async with httpx.AsyncClient(transport=transport,base_url="http://test") as c:
        yield c
