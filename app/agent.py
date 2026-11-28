import json
import os
import time

import google.auth
from google.auth.transport.requests import AuthorizedSession
from prometheus_client import Counter, Histogram, start_http_server

from story import ROLES, claim, finish

jobs = Counter("story_worker_tasks", "Completed inference calls", ["role", "phase"])
latency = Histogram("story_inference_seconds", "Wall time per inference call")
session = None
PERSPECTIVES = {
    "plot": "Advance an unresolved event with a plausible cause and consequence.",
    "character": "Keep motivation, relationships and established character facts consistent.",
    "dialogue": "Use distinct voices and let dialogue change the scene.",
    "critic": "Resolve a continuity problem and preserve the premise and established facts.",
}


def generate(job):
    global session
    p = job["payload"]
    if os.getenv("MODEL_MODE") == "simulated":
        time.sleep(float(os.getenv("SIMULATED_DELAY", "0.02")))
        if job["phase"] == "draft":
            return {"scene": f"{p['premise']} — scene {p['version'] + 1}, told by {job['role']}."}
        approve = job["role"] != "critic" or bool(p["feedback"])
        return {"approve": approve, "feedback": "Keep the protagonist's motivation visible."}
    if session is None:
        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        session = AuthorizedSession(credentials)
    project, model = os.environ["PROJECT"], os.environ["MODEL"]
    url = f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/publishers/google/models/{model}:generateContent"
    instruction = ("Write the next short scene, respecting the premise, established facts and feedback. "
                   'Return JSON with a nonempty string field "scene" and up to three short enduring facts in a string array "new_facts".' if job["phase"] == "draft" else
                   'Review the proposal against the supplied story. Return JSON with boolean "approve" '
                   'and string "feedback". Request revision only for a specific material problem.')
    response = session.post(url, timeout=35, json={
        "systemInstruction": {"parts": [{"text": f"You are the {job['role']} agent. {PERSPECTIVES[job['role']]} {instruction}"}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(p)}]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 1500}})
    response.raise_for_status()
    data = json.loads(response.json()["candidates"][0]["content"]["parts"][-1]["text"])
    if job["phase"] == "draft":
        if not isinstance(data.get("scene"), str) or not data["scene"].strip():
            raise ValueError("Empty scene")
        facts = data.get("new_facts", [])
        if not isinstance(facts, list) or len(facts) > 3 or not all(isinstance(f, str) and 0 < len(f) <= 300 for f in facts):
            raise ValueError("Invalid narrative facts")
    elif type(data.get("approve")) is not bool or not isinstance(data.get("feedback"), str):
        raise ValueError("Invalid review")
    return data


def main():
    role = os.environ["ROLE"]
    assert role in ROLES
    start_http_server(int(os.getenv("METRICS_PORT", "9101")), addr=os.getenv("METRICS_HOST", "0.0.0.0"))
    while True:
        try:
            job = claim(role)
            if not job:
                time.sleep(0.35)
                continue
            try:
                if job["tries"] > 3:
                    raise RuntimeError("Retry limit reached")
                with latency.time():
                    result = generate(job)
                jobs.labels(role, job["phase"]).inc()
            except Exception as exc:
                print(f"Inference failed: {type(exc).__name__}: {str(exc)[:240]}", flush=True)
                if job["tries"] >= 3:
                    finish(job, {"error": type(exc).__name__}, failed=True)
                continue
            finish(job, result)
        except Exception as exc:
            print(type(exc).__name__, str(exc)[:160], flush=True)
            time.sleep(2)


if __name__ == "__main__":
    main()
