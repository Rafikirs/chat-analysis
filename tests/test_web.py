"""Website: access code, upload, analysis and download, with the fake model."""
import importlib
import time

import pytest
from fastapi.testclient import TestClient

from tests.factory import build


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAT_ANALYSIS_FAKE_LLM", "1")
    monkeypatch.setenv("ACCESS_CODES", "alice:good-code,bob:other-code")
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    import web.app
    app_module = importlib.reload(web.app)
    with TestClient(app_module.app) as c:
        yield c


def test_placeholder_code_is_refused(client):
    import web.app
    with pytest.raises(SystemExit):
        web.app.parse_codes("me:change-me")


def test_pages_are_public(client):
    assert client.get("/").status_code == 200
    assert client.get("/export.html").status_code == 200


def test_analysis_needs_a_code(client):
    assert client.get("/api/me").status_code == 401
    r = client.post("/api/access", data={"code": "wrong"})
    assert r.status_code == 401 and r.json()["error"] == "This code is not valid."


def test_full_flow(client, tmp_path):
    assert client.post("/api/access", data={"code": "good-code"}).status_code == 200
    export = build(tmp_path, n=300)
    with open(export, "rb") as f:
        r = client.post("/api/uploads", files={"files": ("chat.zip", f, "application/zip")})
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    # the export is read in the background: wait for the summary
    for _ in range(100):
        job = client.get(f"/api/analyses/{job_id}").json()
        if job["state"] != "importing":
            break
        time.sleep(0.1)
    assert job["state"] == "uploaded" and job["summary"]["messages"] > 0
    assert client.post(f"/api/analyses/{job_id}/start", data={"stance": "blunt"}).status_code == 200
    for _ in range(100):
        state = client.get(f"/api/analyses/{job_id}").json()["state"]
        if state in ("done", "failed"):
            break
        time.sleep(0.1)
    assert state == "done"
    report = client.get(f"/api/analyses/{job_id}/report.md")
    assert report.status_code == 200 and "Annexe A" in report.text
    # another person cannot see this analysis
    client.cookies.clear()
    client.post("/api/access", data={"code": "other-code"})
    assert client.get(f"/api/analyses/{job_id}").status_code == 404


def test_unreadable_file_is_reported_after_upload(client):
    client.post("/api/access", data={"code": "good-code"})
    r = client.post("/api/uploads", files={"files": ("chat.zip", b"not a zip at all", "application/zip")})
    assert r.status_code == 200
    job_id = r.json()["id"]
    for _ in range(100):
        job = client.get(f"/api/analyses/{job_id}").json()
        if job["state"] != "importing":
            break
        time.sleep(0.1)
    assert job["state"] == "import_failed" and "No message recognised" in job["error"]
    # an unreadable file cannot be analysed (and is never charged to the person's count)
    assert client.post(f"/api/analyses/{job_id}/start").status_code == 409


def test_too_expensive_conversation_is_refused(client, tmp_path, monkeypatch):
    import web.app
    real = web.app._conf

    def tiny_cap(job):
        conf = real(job)
        conf["limits"]["max_cost_usd"] = 0.00001
        conf["limits"]["max_messages"] = 100
        return conf

    monkeypatch.setattr(web.app, "_conf", tiny_cap)
    client.post("/api/access", data={"code": "good-code"})
    with open(build(tmp_path, n=300), "rb") as f:
        job_id = client.post("/api/uploads", files={"files": ("chat.zip", f, "application/zip")}).json()["id"]
    for _ in range(100):
        job = client.get(f"/api/analyses/{job_id}").json()
        if job["state"] != "importing":
            break
        time.sleep(0.1)
    assert job["state"] == "too_expensive" and "could not be done" in job["error"]
    assert job["summary"]["messages"] == 100 and job["summary"]["messages_total"] > 100
    assert job["summary"]["media_analysed"] == 0
    # refused before anything is spent, and not counted
    assert client.post(f"/api/analyses/{job_id}/start").status_code == 409
    assert client.get("/api/me").json()["remaining"] is None  # no quota set in tests: nothing counted either way


def test_without_bucket_the_page_falls_back_to_the_server(client):
    client.post("/api/access", data={"code": "good-code"})
    r = client.post("/api/uploads/new", json={"names": ["chat.zip"], "sizes": [10]})
    assert r.status_code == 200 and r.json()["uploads"] is None


def test_direct_upload_to_the_bucket(client, tmp_path, monkeypatch):
    import web.app
    monkeypatch.setattr(web.app, "UPLOAD_BUCKET", "test-bucket")
    monkeypatch.setattr(web.app, "_signed_put_url", lambda key, size: f"https://storage.example/{key}?size={size}")
    client.post("/api/access", data={"code": "good-code"})
    export = build(tmp_path, n=300)
    size = export.stat().st_size
    assert client.post("/api/uploads/new", json={"names": ["a.pdf"], "sizes": [size]}).status_code == 400
    r = client.post("/api/uploads/new", json={"names": ["chat.zip"], "sizes": [size]})
    assert r.status_code == 200, r.text
    body = r.json()
    job_id, up = body["id"], body["uploads"][0]
    assert up["url"].startswith(f"https://storage.example/jobs/{job_id}/uploads/export0.zip")
    assert up["headers"]["x-goog-content-length-range"] == f"{size},{size}"
    # the browser writes the file into the bucket (here: straight onto the "mounted" folder)
    (web.app.JOBS / job_id / "uploads" / "export0.zip").write_bytes(export.read_bytes())
    assert client.post(f"/api/uploads/{job_id}/done").status_code == 200
    for _ in range(100):
        job = client.get(f"/api/analyses/{job_id}").json()
        if job["state"] != "importing":
            break
        time.sleep(0.1)
    assert job["state"] == "uploaded" and job["summary"]["messages"] > 0


def test_search_engines(client):
    r = client.get("/robots.txt", headers={"x-forwarded-host": "chat-analysis.web.app"})
    assert "Sitemap: https://chat-analysis.web.app/sitemap.xml" in r.text and "Disallow: /api/" in r.text
    sm = client.get("/sitemap.xml", headers={"x-forwarded-host": "chat-analysis.web.app"}).text
    assert "<loc>https://chat-analysis.web.app/</loc>" in sm and "export.html" in sm and "upload" not in sm
    assert client.get("/", headers={"host": "chat-analysis-1.europe-west1.run.app"}).headers.get("x-robots-tag") == "noindex"
    assert "x-robots-tag" not in client.get("/", headers={"x-forwarded-host": "chat-analysis.web.app"}).headers
    assert 'name="description"' in client.get("/").text
    assert 'content="noindex"' in client.get("/upload.html").text
