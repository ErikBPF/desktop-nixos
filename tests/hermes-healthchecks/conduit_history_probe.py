"""Exercise native session handlers without starting an agent, model or transport."""
import asyncio
import os
import re
import uuid
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from gateway.config import PlatformConfig
from gateway.platforms.api_server import APIServerAdapter
from hermes_state import SessionDB

BASE = "/api/sessions"
HEADERS = {"Authorization": "Bearer " + os.environ["API_SERVER_KEY"]}


def client_for(db):
    adapter = APIServerAdapter(PlatformConfig())
    adapter._session_db = db
    app = web.Application()
    app.router.add_get(BASE, adapter._handle_list_sessions)
    app.router.add_post(BASE, adapter._handle_create_session)
    app.router.add_get(BASE + "/{session_id}", adapter._handle_get_session)
    app.router.add_get(BASE + "/{session_id}/messages", adapter._handle_session_messages)
    return TestClient(TestServer(app))


async def seed(path, label):
    db = SessionDB(db_path=path)
    try:
        async with client_for(db) as client:
            response = await client.post(BASE, json={"title": label}, headers=HEADERS)
            assert response.status == 201, response.status
            sid = (await response.json())["session"]["id"]
            assert re.fullmatch(r"api_[0-9]{10}_[0-9a-f]{8}", sid)
        # Seed run and response transcripts without dispatching any agent work.
        ids = [sid, "run_" + uuid.uuid4().hex, str(uuid.uuid4())]
        for session_id in ids[1:]:
            db.create_session(session_id, source="api_server")
        for session_id in ids:
            db.append_message(session_id, role="user", content=label + session_id)
        return ids
    finally:
        db.close()


async def main():
    mobile = Path("/opt/data/mobile.db")
    owned = await seed(mobile, "synthetic mobile ")
    foreign = await seed(Path("/opt/data/other.db"), "synthetic unrelated ")
    db = SessionDB(db_path=mobile)
    try:
        async with client_for(db) as client:
            for query in ("", "?limit=200"):
                response = await client.get(BASE + query, headers=HEADERS)
                assert response.status == 200, response.status
                rows = (await response.json())["data"]
                assert sorted(row["id"] for row in rows) == sorted(owned)
            for sid in owned + foreign:
                for suffix in ("", "/messages"):
                    path = BASE + "/" + sid + suffix
                    response = await client.get(path, headers=HEADERS)
                    assert response.status == (200 if sid in owned else 404), response.status
                    if sid in owned and suffix:
                        messages = (await response.json())["data"]
                        assert [m["content"] for m in messages] == ["synthetic mobile " + sid]
    finally:
        db.close()
    print("PASS reopened native session list, details and messages for API, run and UUID IDs, foreign IDs denied")


asyncio.run(main())
