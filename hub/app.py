"""FastAPI server: serves the snapshot and the single-page UI.

    uvicorn hub.app:app --reload --port 8787
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "data" / "snapshot.json"
DECISIONS = ROOT / "data" / "decisions.json"

app = FastAPI(title="Data QA Hub")


def _snap() -> dict:
    if not SNAP.exists():
        raise HTTPException(503, "No snapshot yet. Run: python -m hub.snapshot")
    return json.loads(SNAP.read_text())


def _decisions() -> dict:
    return json.loads(DECISIONS.read_text()) if DECISIONS.exists() else {}


@app.get("/api/snapshot")
def snapshot():
    s = _snap()
    d = _decisions()
    for f in s["flags"]:
        if f["id"] in d:
            f.update(d[f["id"]])
    from . import registry
    s["checks"] = registry.evaluate(s)
    return s


@app.post("/api/flags/{flag_id}/decision")
def decide(flag_id: str, body: dict):
    d = _decisions()
    cur = d.get(flag_id, {})
    d[flag_id] = {"state": body.get("state", cur.get("state", "open")),
                  "notes": body.get("notes", cur.get("notes", [])),
                  "closed_at": body.get("closed_at", cur.get("closed_at"))}
    DECISIONS.write_text(json.dumps(d, indent=1))
    return JSONResponse({"ok": True, "flag": d[flag_id]})


@app.post("/api/refresh")
def refresh():
    from .snapshot import build
    s = build(fixture=False)
    SNAP.write_text(json.dumps(s, indent=1, default=str))
    return {"ok": True, "flags": len(s["flags"])}


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")
