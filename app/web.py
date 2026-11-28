import asyncio
import json
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field
from prometheus_client import make_asgi_app
from starlette.concurrency import run_in_threadpool

from story import db, new_turn

api = FastAPI()
api.mount("/metrics", make_asgi_app())


class Premise(BaseModel):
    premise: str = Field(min_length=1, max_length=2000)


class Turn(BaseModel):
    request_id: uuid.UUID


@api.get("/", response_class=HTMLResponse)
def index():
    return Path(__file__).with_name("index.html").read_text()


@api.get("/ready")
def ready():
    with db() as c:
        c.execute("SELECT 1 FROM rooms LIMIT 1")
    return {"ready": True}


@api.post("/rooms", status_code=201)
def create(body: Premise):
    with db() as c:
        return c.execute("INSERT INTO rooms(id,premise) VALUES (%s,%s) RETURNING *",
                         (uuid.uuid4(), body.premise)).fetchone()


@api.get("/rooms/{room}")
def snapshot(room: uuid.UUID):
    with db() as c:
        row = c.execute("SELECT * FROM rooms WHERE id=%s", (room,)).fetchone()
    if not row:
        raise HTTPException(404)
    return row


@api.post("/rooms/{room}/turns", status_code=202)
def submit(room: uuid.UUID, body: Turn):
    try:
        new_turn(room, body.request_id)
    except KeyError:
        raise HTTPException(404)
    except ValueError:
        raise HTTPException(409)
    return {"id": body.request_id}


@api.get("/turns/{turn}")
def status(turn: uuid.UUID):
    with db() as c:
        row = c.execute("SELECT * FROM turns WHERE id=%s", (turn,)).fetchone()
        if not row:
            raise HTTPException(404)
        row["decisions"] = c.execute("SELECT role,phase,attempt,result FROM jobs WHERE turn_id=%s ORDER BY id",
                                     (turn,)).fetchall()
        return row


def after(room, version):
    with db() as c:
        return c.execute("SELECT version,scene FROM events WHERE room=%s AND version>%s ORDER BY version",
                         (room, version)).fetchall()


@api.get("/rooms/{room}/events")
async def stream(room: uuid.UUID, since: int = 0):
    async def events():
        version = since
        while True:
            for row in await run_in_threadpool(after, room, version):
                version = row["version"]
                yield f"id: {version}\ndata: {json.dumps(row)}\n\n"
            yield ": heartbeat\n\n"
            await asyncio.sleep(1)
    return StreamingResponse(events(), media_type="text/event-stream")
