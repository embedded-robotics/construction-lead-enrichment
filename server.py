"""Web app for the lead enrichment: an API, plus the React pages it serves.

    python server.py        then open http://127.0.0.1:8000
"""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from enrichment import report
from enrichment.core import ROOT, SetupError
from enrichment.leads import read_leads
from run import enrich

OUTPUT = Path(os.getenv("LEAD_OUTPUT_DIR", ROOT / "output"))
RUNS = OUTPUT / "runs"
PAGES = ROOT / "frontend" / "dist"
MAX_FILE = 5_000_000
MAX_LEADS = 200
COMMAND_LINE = "command-line"       # results made with run.py
STEP = re.compile(r"^\s*Step (\d+)[a-d]?\s+(.*)")

load_dotenv(ROOT / ".env")
app = FastAPI(title="Lead enrichment", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
lock = threading.RLock()
runs = {}                           # run id -> run
active = {"run": None, "stop": False}


class Stopped(Exception):
    pass


@app.middleware("http")
async def only_this_computer(request: Request, call_next):
    """Runs cost money, so another website open in the browser must not be able to start one."""
    local = ("127.0.0.1", "localhost", "testserver")
    origin = request.headers.get("origin")
    if request.url.hostname not in local or (origin and urlparse(origin).hostname not in local):
        return JSONResponse({"detail": "This app only accepts requests from this computer."}, status_code=403)
    return await call_next(request)


# ---- runs on disk ------------------------------------------------------------
def save(run):
    folder = RUNS / run["id"]
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / "run.tmp"
    temp.write_text(json.dumps(run, ensure_ascii=False, indent=1), "utf-8")
    temp.replace(folder / "run.json")


def load_all():
    for f in RUNS.glob("*/run.json"):
        try:
            run = json.loads(f.read_text("utf-8"))
        except json.JSONDecodeError:
            continue
        for lead in run["leads"]:
            if lead["state"] == "running":      # the app was closed in the middle of this lead
                lead.update(state="waiting", step=0, message="")
        if run["state"] == "running":
            run["state"] = "stopped"
        runs[run["id"]] = run
    done = [(f, json.loads(f.read_text("utf-8"))) for f in OUTPUT.glob("lead-*/data.json")]
    if done:
        done.sort(key=lambda d: (len(d[1]["lead"]["number"]), d[1]["lead"]["number"]))
        leads = [new_lead(r["lead"], state="done", result=str(f.relative_to(OUTPUT)), headline=report.headline(r),
                          action=report.action(r)[0]) for f, r in done]
        runs[COMMAND_LINE] = {"id": COMMAND_LINE, "file": "Earlier results", "state": "done", "error": "", "leads": leads,
                              "created": max(f.stat().st_mtime for f, _ in done)}


def new_lead(lead, **extra):
    return {"lead": lead, "state": "waiting", "step": 0, "message": "", "started": None, "finished": None, "result": "",
            "headline": "", "action": "", "error": "", **extra}


def get_run(run_id):
    if run_id not in runs:
        raise HTTPException(404, "This run does not exist.")
    return runs[run_id]


def get_result(run_id, index):
    leads = get_run(run_id)["leads"]
    if not 0 <= index < len(leads) or not leads[index]["result"]:
        raise HTTPException(404, "This lead has no result yet.")
    f = OUTPUT / leads[index]["result"]
    if not f.exists():
        raise HTTPException(404, "The result file is missing.")
    return json.loads(f.read_text("utf-8"))


# ---- the worker: one lead after another ----------------------------------------
def work(run):
    try:
        for index, item in enumerate(run["leads"]):
            if item["state"] == "done":
                continue
            if active["stop"]:
                raise Stopped
            with lock:
                item.update(state="running", step=1, message="Starting", started=time.time(), finished=None, error="")
                save(run)

            def say(text, item=item):
                if active["stop"]:
                    raise Stopped
                m = STEP.match(text)
                if m:
                    with lock:
                        item.update(step=int(m.group(1)), message=m.group(2).strip())

            try:
                result = enrich(item["lead"], say=say)
                path = report.save(result, RUNS / run["id"] / str(index + 1)).with_name("data.json")
                with lock:
                    item.update(state="done", step=11, message="", finished=time.time(), result=str(path.relative_to(OUTPUT)),
                                headline=report.headline(result), action=report.action(result)[0])
            except (Stopped, SetupError):
                with lock:
                    item.update(state="waiting", step=0, message="", started=None)
                raise
            except Exception as e:          # one bad lead must not stop the others
                with lock:
                    item.update(state="failed", finished=time.time(), error=f"{type(e).__name__}: {e}"[:300])
            with lock:
                save(run)
        run["state"] = "done"
    except Stopped:
        run["state"] = "stopped"
    except SetupError as e:
        run.update(state="stopped", error=str(e))
    except Exception as e:
        run.update(state="stopped", error=f"The run stopped: {type(e).__name__}: {e}"[:300])
    finally:
        with lock:
            active.update(run=None, stop=False)
            save(run)


# ---- API -----------------------------------------------------------------------
@app.get("/api/status")
def status():
    keys = {k: bool(os.getenv(k, "").strip()) for k in ("SERPER_API_KEY", "ANTHROPIC_API_KEY")}
    return {"missing_keys": [k for k, ok in keys.items() if not ok], "active_run": active["run"]}


@app.get("/api/runs")
def list_runs():
    with lock:
        return [{"id": r["id"], "file": r["file"], "state": r["state"], "created": r["created"], "total": len(r["leads"]),
                 "done": sum(x["state"] == "done" for x in r["leads"])}
                for r in sorted(runs.values(), key=lambda r: -r["created"])]


@app.post("/api/runs", status_code=201)
def create_run(file: UploadFile = File(...)):
    name = Path(file.filename or "leads.xlsx").name[:120]
    if not name.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(400, "Choose an Excel file that ends in .xlsx.")
    data = file.file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(400, "This file is larger than 5 MB.")
    run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    folder = RUNS / run_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "leads.xlsx"
    path.write_bytes(data)
    try:
        leads = read_leads(path)
        if len(leads) > MAX_LEADS:
            raise SetupError(f"This file has {len(leads)} leads. The limit is {MAX_LEADS}.")
    except SetupError as e:
        path.unlink()
        folder.rmdir()
        message = str(e).replace(str(path), name)
        raise HTTPException(400, message) from None
    run = {"id": run_id, "file": name, "state": "ready", "error": "", "created": time.time(), "leads": [new_lead(x) for x in leads]}
    with lock:
        runs[run_id] = run
        save(run)
    return run


@app.get("/api/runs/{run_id}")
def read_run(run_id: str):
    with lock:
        return {**get_run(run_id), "now": time.time(), "stopping": active["run"] == run_id and active["stop"]}


@app.post("/api/runs/{run_id}/start")
def start_run(run_id: str):
    with lock:
        run = get_run(run_id)
        if active["run"]:
            raise HTTPException(409, "Another file is being processed. Wait for it to finish, or stop it first.")
        if run_id == COMMAND_LINE or all(x["state"] == "done" for x in run["leads"]):
            raise HTTPException(409, "Every lead in this file is finished.")
        missing = status()["missing_keys"]
        if missing:
            raise HTTPException(400, f"Add {' and '.join(missing)} to the .env file, then restart the app.")
        active.update(run=run_id, stop=False)
        run.update(state="running", error="")
        save(run)
    threading.Thread(target=work, args=(run,), daemon=True).start()
    return {"ok": True}


@app.post("/api/runs/{run_id}/stop")
def stop_run(run_id: str):
    with lock:
        if active["run"] != run_id:
            raise HTTPException(409, "This file is not being processed.")
        active["stop"] = True
    return {"ok": True}


@app.get("/api/runs/{run_id}/leads/{index}")
def read_lead(run_id: str, index: int):
    r = get_result(run_id, index)
    a = r["answer"]
    facts = {f["id"]: f for f in r["facts"]}
    what, detail = report.action(r)

    def proof(items):
        out = []
        for e in items:
            f = facts.get(e["fact"], {})
            out.append({"claim": e["claim"], **{k: f.get(k, "") for k in ("quote", "url", "date", "doc_type", "grade")},
                        "preview": f.get("preview", False)})
        return out

    return {
        "lead": r["lead"], "headline": report.headline(r), "action": what, "action_detail": detail,
        "answer": {k: v for k, v in a.items() if k not in ("evidence_for", "evidence_against", "gaps", "next_searches")},
        "status": report.STATUS[a["status"]], "link": report.LINKS[a["link"]],
        "contacts": [{**c, "type": report.LEVELS[c["level"]]} for c in a["contacts"]],
        "evidence_for": proof(a["evidence_for"]), "evidence_against": proof(a["evidence_against"]),
        "documents": r["documents"], "not_checked": r["not_checked"], "removed": r["removed"], "run": r["run"],
        "searches": [{"n": s["n"], "query": s["query"], "useful": len(s["useful"]), "total": len(s["urls"]),
                      "found": s["found_project"]} for s in r["searches"]],
    }


@app.get("/api/runs/{run_id}/leads/{index}/report")
def download_report(run_id: str, index: int):
    r = get_result(run_id, index)
    return PlainTextResponse(report.report(r), media_type="text/markdown", headers={
        "Content-Disposition": f'attachment; filename="{report.folder_name(r["lead"])}.md"'})


@app.api_route("/api/{path:path}", methods=["GET", "POST"], include_in_schema=False)
def no_such_api(path: str):
    raise HTTPException(404, "There is nothing at this address.")


if PAGES.exists():
    app.mount("/assets", StaticFiles(directory=PAGES / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def pages(path: str):
        return FileResponse(PAGES / "index.html", headers={"Cache-Control": "no-cache"})

load_all()

if __name__ == "__main__":
    print("Open http://127.0.0.1:8000 in your browser. Press Ctrl+C here to close the app.")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
