"""Chat Analysis website: public pages, analysis reserved to people who have an access code.

Run locally:  uvicorn web.app:app --port 8000   (from the project folder, with .env filled in)

Every secret comes from environment variables (or the .env file, which is never committed):
  GEMINI_API_KEY   Gemini key (project with billing enabled)
  ACCESS_CODES     one personal code per person: "name:code,name2:code2"
  SESSION_SECRET   long random string used to sign the session cookie
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from chat_analysis import metrics, pipeline
from chat_analysis.cli import ROOT, budget, import_exports, load_env
from chat_analysis.config import load_config
from chat_analysis.llm import CostTracker, FakeLLM, Gemini
from chat_analysis.model import load

load_env(ROOT / ".env")

PLACEHOLDER_CODES = {"", "change-me"}
STANCES = {"descriptive", "nuanced", "blunt"}
COOKIE = "__session"  # Firebase Hosting forwards only this cookie name to Cloud Run


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def parse_codes(raw: str) -> dict[str, str]:
    """"alice:abc,bob:xyz" -> {"abc": "alice", "xyz": "bob"} (code -> person)."""
    codes = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        name, _, code = item.partition(":")
        if not code:  # a bare code with no name
            name, code = "guest", name
        code = code.strip()
        if code.lower() in PLACEHOLDER_CODES:
            raise SystemExit("ACCESS_CODES still holds the placeholder code: set real codes in .env.")
        codes[code] = name.strip() or "guest"
    if not codes:
        raise SystemExit("ACCESS_CODES is empty: set at least one code in .env (e.g. ACCESS_CODES=alice:my-code).")
    return codes


CODES = parse_codes(os.environ.get("ACCESS_CODES", ""))
SESSION_SECRET = os.environ.get("SESSION_SECRET") or secrets.token_hex(32)  # random: sessions end on restart
if not os.environ.get("SESSION_SECRET"):
    print("SESSION_SECRET not set: using a random one (people must enter their code again after a restart).")
DATA = Path(os.environ.get("DATA_DIR", ROOT / "data")).resolve()
MAX_UPLOAD = _int_env("MAX_UPLOAD_MB", 500) * 1024 * 1024
MAX_PER_CODE = _int_env("MAX_ANALYSES_PER_CODE", 0)  # 0 = no limit
RETENTION_DAYS = _int_env("RETENTION_DAYS", 7)
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
FAKE = os.environ.get("CHAT_ANALYSIS_FAKE_LLM") == "1"
JOBS = DATA / "jobs"
# When set, the browser sends the export straight to this Cloud Storage bucket (mounted on DATA_DIR) through a
# temporary signed link: no size limit from Cloud Run or Firebase Hosting (32 MB), and no upload held in memory.
UPLOAD_BUCKET = os.environ.get("UPLOAD_BUCKET", "")
JOBS.mkdir(parents=True, exist_ok=True)



@asynccontextmanager
async def lifespan(_app):
    resume_interrupted()
    yield


app = FastAPI(title="Chat Analysis", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
worker = ThreadPoolExecutor(max_workers=1)  # one analysis at a time, the others wait in line
importer = ThreadPoolExecutor(max_workers=1)  # reads uploaded exports, without waiting behind an analysis
lock = threading.Lock()
queue: list[str] = []
failures: dict[str, list[float]] = defaultdict(list)


# ---------- session ----------

def _sign(name: str) -> str:
    payload = base64.urlsafe_b64encode(name.encode()).decode()
    mac = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{mac}"


def _who(request: Request) -> str | None:
    token = request.cookies.get(COOKIE, "")
    payload, _, mac = token.partition(".")
    good = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not payload or not hmac.compare_digest(mac, good):
        return None
    name = base64.urlsafe_b64decode(payload.encode()).decode()
    return name if name in CODES.values() else None  # a removed code ends its sessions


def _require(request: Request) -> str:
    who = _who(request)
    if not who:
        raise HTTPException(401, "Access code required.")
    return who


def _check_code(code: str) -> str | None:
    found = None
    for real, name in CODES.items():  # constant-time comparison with every code
        if hmac.compare_digest(code.encode(), real.encode()):
            found = name
    return found


@app.post("/api/access")
def access(request: Request, response: Response, code: str = Form(...)):
    ip = request.client.host if request.client else "?"
    now = time.time()
    failures[ip] = [t for t in failures[ip] if now - t < 900]
    if len(failures[ip]) >= 10:
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    name = _check_code(code.strip())
    if not name:
        failures[ip].append(now)
        raise HTTPException(401, "This code is not valid.")
    response.set_cookie(COOKIE, _sign(name), max_age=30 * 86400, httponly=True,
                        samesite="lax", secure=COOKIE_SECURE)
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    who = _require(request)
    return {"remaining": _remaining(who)}


# ---------- jobs ----------

def _job_dir(job_id: str) -> Path:
    if not job_id.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(404)
    d = JOBS / job_id
    if not (d / "job.json").exists():
        raise HTTPException(404, "Analysis not found.")
    return d


def _read(d: Path) -> dict:
    return json.loads((d / "job.json").read_text(encoding="utf-8"))


def _write(d: Path, job: dict) -> None:
    tmp = d / "job.json.tmp"
    tmp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / "job.json")


def _update(d: Path, **changes) -> None:
    with lock:
        job = _read(d)
        job.update(changes)
        _write(d, job)


def _own(request: Request, job_id: str) -> tuple[Path, dict]:
    who = _require(request)
    d = _job_dir(job_id)
    job = _read(d)
    if job["owner"] != who:
        raise HTTPException(404, "Analysis not found.")
    return d, job


def _usage() -> Counter:
    f = DATA / "usage.json"
    return Counter(json.loads(f.read_text())) if f.exists() else Counter()


def _remaining(who: str) -> int | None:
    return None if not MAX_PER_CODE else max(0, MAX_PER_CODE - _usage()[who])


def _cleanup() -> None:
    """Deletes analyses (uploads and reports) older than RETENTION_DAYS."""
    limit = time.time() - RETENTION_DAYS * 86400
    for d in JOBS.iterdir():
        if d.is_dir() and d.stat().st_mtime < limit:
            shutil.rmtree(d, ignore_errors=True)


def _conf(job: dict) -> dict:
    conf = load_config(ROOT / "config.toml")
    if job.get("stance") in STANCES:
        conf["analysis"]["stance"] = job["stance"]
    return conf


class NewUpload(BaseModel):
    names: list[str]
    sizes: list[int]


def _signed_put_url(key: str, size: int) -> str:
    """Temporary link (2 h) that lets the browser write one object of exactly `size` bytes into the bucket."""
    import google.auth
    from google.auth.transport.requests import Request as AuthRequest
    from google.cloud import storage

    credentials, _ = google.auth.default()
    credentials.refresh(AuthRequest())  # Cloud Run's identity signs through the IAM API (no key file)
    blob = storage.Client(credentials=credentials).bucket(UPLOAD_BUCKET).blob(key)
    return blob.generate_signed_url(
        version="v4", expiration=timedelta(hours=2), method="PUT", content_type="application/octet-stream",
        headers={"x-goog-content-length-range": f"{size},{size}"},
        service_account_email=credentials.service_account_email, access_token=credentials.token)


def _new_job(request: Request, names: list[str]) -> tuple[str, Path, list[Path]]:
    who = _require(request)
    if _remaining(who) == 0:
        raise HTTPException(403, "You have used all your analyses.")
    if not names or not all((n or "").lower().endswith((".zip", ".txt")) for n in names):
        raise HTTPException(400, "Please send the .zip file exported from WhatsApp.")
    _cleanup()
    job_id = secrets.token_urlsafe(16)
    d = JOBS / job_id
    (d / "uploads").mkdir(parents=True)
    targets = [d / "uploads" / f"export{i}{Path(n).suffix.lower()}" for i, n in enumerate(names)]
    return job_id, d, targets


@app.post("/api/uploads/new")
def new_upload(request: Request, body: NewUpload):
    """Step 1 of a direct upload: returns one signed link per file. Without a bucket, the page falls back
    to sending the file to /api/uploads."""
    if not UPLOAD_BUCKET:
        _require(request)
        return {"id": None, "uploads": None}
    if len(body.names) != len(body.sizes) or sum(body.sizes) > MAX_UPLOAD:
        raise HTTPException(413, f"File too large (maximum {MAX_UPLOAD // 1024 // 1024} MB).")
    job_id, d, targets = _new_job(request, body.names)
    uploads = [{"url": _signed_put_url(t.relative_to(DATA).as_posix(), size),
                "headers": {"Content-Type": "application/octet-stream",
                            "x-goog-content-length-range": f"{size},{size}"}}
               for t, size in zip(targets, body.sizes)]
    _write(d, {"id": job_id, "owner": _require(request), "state": "uploading", "step": None, "created": time.time(),
               "names": body.names, "files": [t.name for t in targets], "sizes": body.sizes})
    return {"id": job_id, "uploads": uploads}


@app.post("/api/uploads/{job_id}/done")
def upload_done(request: Request, job_id: str):
    """Step 2 of a direct upload: the browser has written every file; read them in the background."""
    d, job = _own(request, job_id)
    if job["state"] != "uploading":
        return {"id": job_id}
    _update(d, state="importing")
    importer.submit(_import, job_id)
    return {"id": job_id}


def _wait_for_uploads(d: Path, job: dict) -> list[Path]:
    """Files written to the bucket can take a moment to show up on the mounted volume."""
    paths = [d / "uploads" / name for name in job["files"]]
    for _ in range(60):
        if all(p.exists() and p.stat().st_size == size for p, size in zip(paths, job["sizes"])):
            return paths
        time.sleep(2)
    raise ValueError("uploaded files not found")


@app.post("/api/uploads")
def upload(request: Request, files: list[UploadFile] = File(...)):
    """Saves the export(s) and returns at once; the summary is ready a little later (/api/analyses/{id})."""
    who = _require(request)
    if _remaining(who) == 0:
        raise HTTPException(403, "You have used all your analyses.")
    _cleanup()
    job_id = secrets.token_urlsafe(16)
    d = JOBS / job_id
    up = d / "uploads"
    up.mkdir(parents=True)
    total = 0
    paths = []
    for i, f in enumerate(files):
        if not (f.filename or "").lower().endswith((".zip", ".txt")):
            shutil.rmtree(d, ignore_errors=True)
            raise HTTPException(400, "Please send the .zip file exported from WhatsApp.")
        target = up / f"export{i}{Path(f.filename).suffix.lower()}"
        with target.open("wb") as out:
            while chunk := f.file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_UPLOAD:
                    out.close()
                    shutil.rmtree(d, ignore_errors=True)
                    raise HTTPException(413, f"File too large (maximum {MAX_UPLOAD // 1024 // 1024} MB).")
                out.write(chunk)
        paths.append(target)

    job = {"id": job_id, "owner": who, "state": "importing", "step": None, "created": time.time(),
           "names": [f.filename for f in files]}
    _write(d, job)
    importer.submit(_import, job_id)  # reading a large export takes minutes: done in the background
    return {"id": job_id}


def _import(job_id: str) -> None:
    """Reads the uploaded export(s) (free), then stores a summary so the person can decide to pay."""
    d = JOBS / job_id
    try:
        job = _read(d)
        conf = _conf(job)
        paths = _wait_for_uploads(d, job) if job.get("files") else sorted((d / "uploads").iterdir())
        messages = import_exports(paths, d / "out" / "work", conf)
        if not messages:
            raise ValueError("no message recognised")
        stats = metrics.compute(messages, conf["analysis"]["session_gap_hours"])
        _, _, info = budget(messages, d / "out" / "work", conf)
        summary = {"messages": info["messages_kept"], "messages_total": info["messages_total"],
                   "participants": [p for p in stats["participants"] if p],
                   "start": stats["start"], "end": stats["end"],
                   "media": info["media_total"], "media_analysed": info["media_analysed"]}
        if info["refused"]:
            _update(d, state="too_expensive", summary=summary,
                    error="This conversation is too large to be analysed. The analysis could not be done.")
        else:
            _update(d, state="uploaded", summary=summary)
    except Exception as e:  # noqa: BLE001
        print(f"Import {job_id} failed: {e!r}")
        shutil.rmtree(d / "uploads", ignore_errors=True)
        shutil.rmtree(d / "out", ignore_errors=True)
        _update(d, state="import_failed", error="No message recognised. Check that this is a WhatsApp export.")


def _run(job_id: str) -> None:
    d = JOBS / job_id
    try:
        with lock:
            if job_id in queue:
                queue.remove(job_id)
        job = _read(d)
        _update(d, state="running", step="media")
        conf = _conf(job)
        out = d / "out"
        messages = load(out / "work" / "messages.jsonl")
        llm = (FakeLLM if FAKE else Gemini)(conf, CostTracker(conf["prices"], out / "work" / "costs.json"))
        problems = llm.check_models()
        if problems:
            raise RuntimeError("Models unavailable: " + "; ".join(problems))
        pipeline.run(messages, llm, conf, out, context=job.get("context", ""),
                     progress=lambda step: _update(d, step=step))
        shutil.rmtree(d / "uploads", ignore_errors=True)  # the conversation itself is no longer needed
        shutil.rmtree(out / "work" / "media", ignore_errors=True)
        _update(d, state="done", step=None, finished=time.time())
    except Exception as e:  # noqa: BLE001
        print(f"Analysis {job_id} failed: {e!r}")
        _update(d, state="failed", error="The analysis failed. Run it again: what is already done is not paid for twice.")


def _enqueue(job_id: str) -> None:
    with lock:
        queue.append(job_id)
    worker.submit(_run, job_id)


@app.post("/api/analyses/{job_id}/start")
def start(request: Request, job_id: str, context: str = Form(""), stance: str = Form("nuanced")):
    d, job = _own(request, job_id)
    if job["state"] in ("queued", "running", "done"):
        return {"ok": True}
    if job["state"] in ("importing", "import_failed"):
        raise HTTPException(409, "The file has not been read yet.")
    if job["state"] == "too_expensive":
        raise HTTPException(409, job.get("error") or "This conversation is too long to analyse.")
    first = job["state"] == "uploaded"
    if first:
        if _remaining(job["owner"]) == 0:
            raise HTTPException(403, "You have used all your analyses.")
        with lock:
            usage = _usage()
            usage[job["owner"]] += 1
            (DATA / "usage.json").write_text(json.dumps(usage))
    _update(d, state="queued", context=context[:2000], stance=stance if stance in STANCES else "nuanced",
            error=None)
    _enqueue(job_id)
    return {"ok": True}


@app.get("/api/analyses/{job_id}")
def status(request: Request, job_id: str):
    _, job = _own(request, job_id)
    with lock:
        position = queue.index(job_id) if job_id in queue else None
    return {"state": job["state"], "step": job.get("step"), "steps": pipeline.STEPS,
            "summary": job.get("summary"), "position": position, "error": job.get("error"),
            "has_html": (JOBS / job_id / "out" / "report.html").exists()}


@app.get("/api/analyses/{job_id}/report.{fmt}")
def download(request: Request, job_id: str, fmt: str):
    d, job = _own(request, job_id)
    if fmt not in ("html", "md") or job["state"] != "done":
        raise HTTPException(404, "Report not found.")
    path = d / "out" / f"report.{fmt}"
    if not path.exists():
        raise HTTPException(404, "Report not found.")
    if fmt == "html" and request.query_params.get("print") == "1":
        page = path.read_text(encoding="utf-8").replace(
            "</body>", "<script>window.addEventListener('load',()=>window.print())</script></body>")
        return HTMLResponse(page)
    if fmt == "html" and request.query_params.get("view") == "1":
        return FileResponse(path, media_type="text/html")
    return FileResponse(path, filename=f"chat-analysis-report.{fmt}")


def resume_interrupted() -> None:
    """Analyses interrupted by a restart start again: finished steps are not paid twice."""
    for d in sorted(JOBS.iterdir(), key=lambda p: p.stat().st_mtime):
        if not (d / "job.json").exists():
            continue
        state = _read(d)["state"]
        if state in ("queued", "running"):
            _enqueue(d.name)
        elif state == "importing":
            importer.submit(_import, d.name)


# ---------- search engines ----------

PUBLIC_PAGES = ["/", "/export.html"]


def _origin(request: Request) -> str:
    """Public address as the visitor sees it (Firebase Hosting passes the original host along)."""
    host = request.headers.get("x-forwarded-host") or request.url.netloc
    return f"https://{host.split(',')[0].strip()}"


@app.middleware("http")
async def hide_run_app_address(request: Request, call_next):
    """The site has a short public address: keep the long Cloud Run one out of search results."""
    response = await call_next(request)
    if (request.headers.get("x-forwarded-host") or request.url.hostname or "").endswith(".run.app"):
        response.headers["X-Robots-Tag"] = "noindex"
    return response


@app.get("/robots.txt", include_in_schema=False)
def robots(request: Request):
    return Response(f"User-agent: *\nDisallow: /api/\nSitemap: {_origin(request)}/sitemap.xml\n", media_type="text/plain")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap(request: Request):
    urls = "".join(f"<url><loc>{_origin(request)}{p}</loc></url>" for p in PUBLIC_PAGES)
    return Response('<?xml version="1.0" encoding="UTF-8"?>'
                    f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
                    media_type="application/xml")


@app.exception_handler(StarletteHTTPException)
def http_error(_: Request, exc: StarletteHTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
