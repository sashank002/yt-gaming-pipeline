"""Pipeline Studio API.  Start:  ./vp studio   ->  http://127.0.0.1:8766

Local only (127.0.0.1). The React app (app/web/dist) is served from the same port.
"""
import asyncio
import json
import mimetypes
import subprocess
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import jobs, part, projects, store

WEB = Path(__file__).resolve().parent.parent / "web" / "dist"
app = FastAPI(title="Pipeline Studio")


@app.on_event("startup")
def _startup():
    store.init()
    jobs.start()


@app.exception_handler(ValueError)
async def _bad(_, e):
    return JSONResponse({"error": str(e)}, 400)


@app.exception_handler(PermissionError)
async def _locked(_, e):
    return JSONResponse({"error": str(e), "locked": True}, 403)


# ---------------------------------------------------------------- projects + script

@app.get("/api/projects")
def list_projects():
    return projects.list_projects()


@app.get("/api/project")
def project(name: str):
    return projects.detail(name)


@app.put("/api/script")
def save_script(name: str, body: dict = Body(...)):
    projects.save_script(name, body["lines"])
    return projects.detail(name)


@app.post("/api/check")
def check(name: str, body: dict = Body(...)):
    """Instant checks for unsaved edits (no TTS): returns warnings per line."""
    d = projects.detail(name)
    saved = {l["n"]: l for l in d["lines"]}
    res = projects.check_lines(body["lines"], d["dialogue"], d["duration"])
    out = []
    for ln, w in zip(body["lines"], res):
        old = saved.get(ln.get("orig_n"))
        same = old and all(old.get(k) == ln.get(k) for k in ("at", "until", "caption_hi", "tts_hi", "over_dialogue", "mood",  # untouched line?
                                                                 "event_end"))
        # an untouched line keeps its exact warnings from the draft report instead of rough estimates
        out.append(old["warnings"] if same and old.get("timing") == "exact"
                   else [{"level": a, "code": b, "text": c} for a, b, c in w])
    return out


@app.post("/api/approve")
def approve(body: dict = Body(...)):
    name, item = body["name"], body["item"]
    w = projects.long_dir(name) / "work"
    path = {"script": w / "voiceover_hi.json", "cutlist": w / "cutlist.json"}[item]
    if body.get("undo"):
        store.unapprove(name, item)
    else:
        store.approve(name, item, path, body.get("note", ""))
    # keep work/approvals.json in step (the pipeline docs say: read it before rendering)
    ap = projects.jload(w / "approvals.json", {}) or {}
    if body.get("undo"):
        ap.pop(item, None)
    else:
        ap[item] = {"at": store.now(), "note": body.get("note", ""), "hash": store.file_hash(path), "by": "studio"}
    (w / "approvals.json").write_text(json.dumps(ap, indent=2, ensure_ascii=False))
    return projects.detail(name)


# ---------------------------------------------------------------- jobs

@app.post("/api/jobs")
def submit(body: dict = Body(...)):
    return {"id": jobs.submit(body["name"], body["action"], body.get("params"))}


@app.post("/api/jobs/cancel")
def cancel(body: dict = Body(...)):
    jobs.cancel(body["id"])
    return {"ok": True}


@app.get("/api/jobs")
def job_list():
    return {"live": jobs.snapshot(), "history": store.recent_jobs()}


@app.get("/api/jobs/stream")
async def job_stream(request: Request):
    async def gen():
        seen = -1
        while not await request.is_disconnected():
            if jobs._version[0] != seen:  # only send when something changed
                seen = jobs._version[0]
                yield f"data: {json.dumps(jobs.snapshot(), ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.5)
    return StreamingResponse(gen(), media_type="text/event-stream")


# ---------------------------------------------------------------- phase 2: dashboard, new part, cut list, render,
#                                                                   thumbnails, upload, cleanup

@app.get("/api/dashboard")
def dashboard():
    return part.dashboard()


@app.get("/api/recordings")
def recordings():
    return part.recordings()


@app.post("/api/new_part")
def new_part(body: dict = Body(...)):
    return part.new_part(body["game"], body["number"], body["path"], bool(body.get("nudity")))


@app.get("/api/cutlist")
def cutlist(name: str):
    return part.cutlist_view(name)


@app.post("/api/cutlist/stretch")
def cut_stretch(body: dict = Body(...)):
    return part.cut_stretch(body["name"], body["start"], body["end"], bool(body.get("cut", True)),
                            bool(body.get("override")), body.get("reason"))


@app.post("/api/proxy_frames")
def proxy_frames(body: dict = Body(...)):
    return part.proxy_frames(body["name"], body["times"])


@app.get("/api/render")
def render_view(name: str):
    return part.render_view(name)


@app.post("/api/record_guide")
def record_guide(body: dict = Body(...)):
    return part.record_guide(body["name"])


@app.get("/api/thumbs")
def thumbs(name: str):
    return part.thumbs_view(name)


@app.post("/api/still")
def still(body: dict = Body(...)):
    return part.grab_still(body["name"], body["t"])


@app.get("/api/metadata")
def metadata(name: str):
    return part.metadata_view(name)


@app.post("/api/checklist")
def checklist(body: dict = Body(...)):
    return part.save_checklist(body["name"], body["items"])


@app.post("/api/uploaded")
def uploaded(body: dict = Body(...)):
    return part.mark_uploaded(body["name"], bool(body.get("undo")))


@app.get("/api/cleanup")
def cleanup_dry(name: str):
    return part.cleanup_dry(name)


# ---------------------------------------------------------------- frames + media

@app.get("/api/frames")
def frames(name: str, start: float, end: float, every: float = 1.5):
    return projects.frames(name, start, end, every)


@app.get("/media")
def media(name: str, path: str, request: Request):
    f = projects.resolve_media(name, path)
    size = f.stat().st_size
    ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
    rng = request.headers.get("range")
    if not rng:
        return FileResponse(f, media_type=ctype, headers={"Accept-Ranges": "bytes", "Cache-Control": "no-cache"})
    a, _, b = rng.replace("bytes=", "").partition("-")
    start = int(a) if a else max(0, size - int(b))  # 'bytes=a-b', 'bytes=a-' or suffix form 'bytes=-n'
    end = min(int(b), size - 1) if a and b else size - 1

    def body():
        with open(f, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(1 << 20, left))
                if not chunk:
                    break
                left -= len(chunk)
                yield chunk
    return StreamingResponse(body(), status_code=206, media_type=ctype, headers={
        "Content-Range": f"bytes {start}-{end}/{size}", "Accept-Ranges": "bytes",
        "Content-Length": str(end - start + 1), "Cache-Control": "no-cache"})


# ---------------------------------------------------------------- own voice (per-line recordings + free takes)

EXT = {"audio/webm": "webm", "audio/mp4": "m4a", "audio/ogg": "ogg"}


def _mv(name):
    d = projects.long_dir(name) / "work" / "myvoice"
    d.mkdir(parents=True, exist_ok=True)
    return d


@app.post("/api/record")
async def record(name: str, line: int, request: Request):
    d = _mv(name)
    ext = EXT.get(request.headers.get("content-type", "").split(";")[0], "webm")
    for old in d.glob(f"line_{line:02d}.*"):
        old.unlink()
    (d / f"line_{line:02d}.{ext}").write_bytes(await request.body())
    store.log_event(name, "record_line", {"line": line})
    return {"ok": True, "file": f"line_{line:02d}.{ext}"}


@app.post("/api/take")
async def take(name: str, at: float, request: Request):
    d = _mv(name)
    (d / "takes").mkdir(exist_ok=True)
    ext = EXT.get(request.headers.get("content-type", "").split(";")[0], "webm")
    fname = f"takes/take_{int(round(at, 2) * 1000):08d}.{ext}"
    (d / fname).write_bytes(await request.body())
    takes = [t for t in projects.jload(d / "takes.json", []) if t["file"] != fname] + [{"at": round(at, 2), "file": fname}]
    (d / "takes.json").write_text(json.dumps(sorted(takes, key=lambda t: t["at"]), indent=2))
    store.log_event(name, "record_take", {"at": at})
    return {"ok": True, "file": fname}


@app.post("/api/delete_take")
def delete_take(body: dict = Body(...)):
    d = _mv(body["name"])
    takes = projects.jload(d / "takes.json", [])
    hit = [t for t in takes if t["file"] == body["file"]]
    if not hit:
        raise ValueError("unknown take")
    (d / "removed").mkdir(exist_ok=True)
    src = d / hit[0]["file"]
    if src.exists():
        src.rename(d / "removed" / f"{store.now().replace(':', '')}_{src.name}")   # never hard-delete the user's voice
    (d / "takes.json").write_text(json.dumps([t for t in takes if t["file"] != body["file"]], indent=2))
    return {"ok": True}


@app.post("/api/delete_recording")
def delete_recording(body: dict = Body(...)):
    d = _mv(body["name"])
    (d / "removed").mkdir(exist_ok=True)
    for old in d.glob(f"line_{int(body['line']):02d}.*"):
        old.rename(d / "removed" / f"{store.now().replace(':', '')}_{old.name}")
    return {"ok": True}


@app.post("/api/enhance")
def enhance(body: dict = Body(...)):
    d = _mv(body["name"])
    if body.get("take"):
        src, stem = d / body["take"], Path(body["take"]).stem
    else:
        stem = f"line_{int(body['line']):02d}"
        src = next(iter(sorted(d.glob(f"{stem}.*"))), None)
    if src is None or d.resolve() not in src.resolve().parents or not src.exists():
        raise ValueError("no recording")
    from voice import enhance_my_voice
    out = d / "preview" / f"{stem}.wav"
    out.parent.mkdir(exist_ok=True)
    enhance_my_voice(src, out)
    return {"ok": True, "file": f"work/myvoice/preview/{out.name}"}


@app.post("/api/voice_settings")
def voice_settings(body: dict = Body(...)):
    d = _mv(body["name"])
    (d / "settings.json").write_text(json.dumps({"ai_lines": bool(body["ai_lines"])}))
    return {"ok": True}


# ---------------------------------------------------------------- web app

if WEB.exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        return FileResponse(WEB / "index.html")


def serve(port=8766, open_browser=True):
    import uvicorn
    url = f"http://127.0.0.1:{port}"
    if not WEB.exists():
        print("note: the web app isn't built yet: cd app/web && npm install && npm run build")
    print(f"Pipeline Studio: {url}  (Ctrl+C to stop)")
    if open_browser:
        subprocess.Popen(["sh", "-c", f"sleep 1.5; open {url}"])
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
