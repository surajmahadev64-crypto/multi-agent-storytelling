import json
import os
import time
import uuid
from pathlib import Path
from typing import TypedDict

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from langgraph.graph import END, START, StateGraph

ROLES = ("plot", "character", "dialogue", "critic")


def db():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=5)


def initialize():
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock(6431024)")
        c.execute(Path(__file__).with_name("schema.sql").read_text())


def enqueue(c, turn, phase, role, data):
    c.execute("""INSERT INTO jobs(turn_id,role,phase,attempt,payload)
                 VALUES (%s,%s,%s,%s,%s)""",
              (turn["id"], role, phase, turn["attempt"], Jsonb(data)))


def draft(c, turn, room, feedback=None):
    enqueue(c, turn, "draft", turn["author"], {
        "premise": room["premise"], "recent_scenes": room["scenes"][-4:],
        "established_facts": room["facts"], "version": room["version"], "feedback": feedback or []})


def new_turn(room_id, request_id):
    with db() as c:
        room = c.execute("SELECT * FROM rooms WHERE id=%s FOR UPDATE", (room_id,)).fetchone()
        if not room:
            raise KeyError
        turn = c.execute("""INSERT INTO turns(id,room,base,author) VALUES (%s,%s,%s,%s)
                          ON CONFLICT DO NOTHING RETURNING *""",
                         (request_id, room_id, room["version"], ROLES[room["version"] % 4])).fetchone()
        if turn:
            draft(c, turn, room)
        elif c.execute("SELECT room FROM turns WHERE id=%s", (request_id,)).fetchone()["room"] != room_id:
            raise ValueError("Request ID belongs to another room")


class Decision(TypedDict):
    stale: bool
    rejected: bool
    attempt: int
    action: str


def decision(s):
    if s["stale"] or s["rejected"]:
        return {"action": "revise" if s["attempt"] < 2 else "rejected"}
    return {"action": "commit"}


graph = StateGraph(Decision)
graph.add_node("evaluate_reviews", decision)
graph.add_edge(START, "evaluate_reviews")
graph.add_edge("evaluate_reviews", END)
coordinator = graph.compile()


def claim(role):
    token = uuid.uuid4()
    with db() as c:
        return c.execute("""WITH next AS (
            SELECT j.id FROM jobs j JOIN turns t ON t.id=j.turn_id
            WHERE j.role=%s AND t.status='pending' AND result IS NULL
            AND (expires IS NULL OR expires < now()) ORDER BY j.id LIMIT 1
            FOR UPDATE OF j SKIP LOCKED)
            UPDATE jobs SET lease=%s, expires=now()+ interval '60 seconds', tries=tries+1
            FROM next WHERE jobs.id=next.id RETURNING jobs.*""", (role, token)).fetchone()


def finish(job, result, failed=False):
    with db() as c:
        turn = c.execute("SELECT * FROM turns WHERE id=%s FOR UPDATE", (job["turn_id"],)).fetchone()
        if turn["status"] != "pending":
            return
        accepted = c.execute("""UPDATE jobs SET result=%s WHERE id=%s AND lease=%s
                                AND result IS NULL AND expires>now() RETURNING id""",
                             (Jsonb(result), job["id"], job["lease"])).fetchone()
        if not accepted:
            return
        if failed:
            c.execute("UPDATE turns SET status='failed',finished=now() WHERE id=%s", (turn["id"],))
            return
        if job["phase"] == "draft":
            for role in ROLES:
                if role != turn["author"]:
                    enqueue(c, turn, "review", role, {**job["payload"], "proposal": result["scene"], "new_facts": result.get("new_facts", [])})
            return
        reviews = c.execute("""SELECT result FROM jobs WHERE turn_id=%s AND attempt=%s
                               AND phase='review' ORDER BY id""", (turn["id"], turn["attempt"])).fetchall()
        if any(r["result"] is None for r in reviews):
            return
        room = c.execute("SELECT * FROM rooms WHERE id=%s FOR UPDATE", (turn["room"],)).fetchone()
        comments = [r["result"]["feedback"] for r in reviews if not r["result"]["approve"]]
        stale = room["version"] != turn["base"]
        action = coordinator.invoke({"stale": stale, "rejected": bool(comments),
                                     "attempt": turn["attempt"], "action": ""})["action"]
        if action == "revise":
            turn = c.execute("UPDATE turns SET attempt=attempt+1,base=%s WHERE id=%s RETURNING *",
                             (room["version"], turn["id"])).fetchone()
            draft(c, turn, room, comments + (["Reconsider against the latest scene."] if stale else [])
                  + ["Previous draft: " + job["payload"]["proposal"]])
            return
        if action == "commit":
            scene = job["payload"]["proposal"]
            facts = list(dict.fromkeys(room["facts"] + job["payload"].get("new_facts", [])))
            c.execute("UPDATE rooms SET version=version+1, scenes=scenes || %s, facts=%s WHERE id=%s",
                      (Jsonb([scene]), Jsonb(facts), room["id"]))
            c.execute("INSERT INTO events VALUES (%s,%s,%s,%s)",
                      (room["id"], room["version"] + 1, scene, turn["id"]))
        c.execute("UPDATE turns SET status=%s,finished=now() WHERE id=%s",
                  ("committed" if action == "commit" else action, turn["id"]))
