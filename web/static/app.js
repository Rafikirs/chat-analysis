// Chat Analysis: small helpers for each page (no framework, no build step).

const STEP_LABELS = {
  media: "Voice notes and photos",
  metrics: "Computing the numbers",
  reading: "Reading the conversation, period by period",
  portraits: "Portraits of the participants",
  outline: "Report outline",
  writing: "Writing",
  report: "Checking quotes and laying out the report",
};

async function api(path, options = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...options });
  let data = {};
  try { data = await res.json(); } catch (_) { /* empty body */ }
  if (res.status === 401 && !path.endsWith("/api/access")) {
    location.href = "/access.html";
    throw new Error("auth");
  }
  if (!res.ok) throw new Error(data.error || "Something went wrong. Please try again.");
  return data;
}

function initTabs() {
  const tabs = document.querySelectorAll("[role=tab]");
  tabs.forEach((tab) => tab.addEventListener("click", () => {
    tabs.forEach((t) => {
      const on = t === tab;
      t.setAttribute("aria-selected", on);
      document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
    });
  }));
  if (/android/i.test(navigator.userAgent)) document.getElementById("tab-android").click();
}

function initAccess() {
  const form = document.getElementById("form");
  const error = document.getElementById("error");
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    error.textContent = "";
    try {
      await api("/api/access", { method: "POST", body: new FormData(form) });
      location.href = "/upload.html";
    } catch (err) {
      error.textContent = err.message;
    }
  });
}

function initUpload() {
  const drop = document.getElementById("drop");
  const input = document.getElementById("zip");
  const error = document.getElementById("error");
  const form = document.getElementById("form");
  let jobId = null;

  api("/api/me").then((me) => {
    if (me.remaining !== null && me.remaining !== undefined) {
      const el = document.getElementById("remaining");
      el.textContent = `Analyses left with your code: ${me.remaining}`;
      el.hidden = false;
    }
  }).catch(() => {});

  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => send(e.dataTransfer.files));
  input.addEventListener("change", () => send(input.files));

  function send(files) {
    if (!files.length) return;
    error.textContent = "";
    form.hidden = true;
    document.getElementById("sending").hidden = false;
    document.getElementById("sendingText").textContent = "Uploading the file…";
    const names = [...files].map((f) => f.name);
    const sizes = [...files].map((f) => f.size);
    // Ask for direct upload links to Cloud Storage; without them, send the file to the server itself.
    fetch("/api/uploads/new", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ names, sizes }) })
      .then(async (r) => {
        const res = await r.json().catch(() => ({}));
        if (r.status === 401) { location.href = "/access.html"; return; }
        if (!r.ok) throw new Error(res.error || "The upload failed. Please try again.");
        if (res.uploads) sendDirect(files, res.id, res.uploads);
        else sendToServer(files);
      })
      .catch((e) => uploadFailed(e.message));
  }

  function uploadFailed(message) {
    document.getElementById("sending").hidden = true;
    error.textContent = message || "The upload failed. Check your connection.";
  }

  function progress(loaded, total) {
    document.getElementById("sendBar").style.width = `${Math.round((loaded / total) * 100)}%`;
    if (loaded === total) document.getElementById("sendingText").textContent = "Finishing the upload…";
  }

  function received(files) {
    document.getElementById("sendingText").textContent =
      "File received. Reading the conversation… this can take several minutes for a large export. Keep this page open.";
    document.getElementById("sendBar").style.width = "100%";
    waitForSummary(files);
  }

  // One PUT per file, straight to the storage bucket (XHR rather than fetch: it reports upload progress).
  function sendDirect(files, id, uploads) {
    const total = [...files].reduce((n, f) => n + f.size, 0);
    let done = 0;
    const next = (i) => {
      if (i === files.length) {
        jobId = id;
        api(`/api/uploads/${encodeURIComponent(id)}/done`, { method: "POST" })
          .then(() => received(files)).catch((e) => uploadFailed(e.message));
        return;
      }
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", uploads[i].url);
      for (const [k, v] of Object.entries(uploads[i].headers)) xhr.setRequestHeader(k, v);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) progress(done + e.loaded, total); };
      xhr.onload = () => {
        if (xhr.status !== 200) { uploadFailed("The upload failed. Please try again."); return; }
        done += files[i].size;
        next(i + 1);
      };
      xhr.onerror = () => uploadFailed();
      xhr.send(files[i]);
    };
    next(0);
  }

  function sendToServer(files) {
    const data = new FormData();
    for (const f of files) data.append("files", f);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/uploads");
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) progress(e.loaded, e.total); };
    xhr.onload = () => {
      let res = {};
      try { res = JSON.parse(xhr.responseText); } catch (_) { /* not JSON */ }
      if (xhr.status === 401) { location.href = "/access.html"; return; }
      if (xhr.status !== 200) { uploadFailed(res.error || "The upload failed. Please try again."); return; }
      jobId = res.id;
      received(files);
    };
    xhr.onerror = () => uploadFailed();
    xhr.send(data);
  }

  // The server reads the export in the background; ask it every few seconds until the summary is ready.
  async function waitForSummary(files) {
    const sending = document.getElementById("sending");
    let job;
    try {
      job = await api(`/api/analyses/${encodeURIComponent(jobId)}`);
    } catch (e) {
      sending.hidden = true;
      error.textContent = e.message;
      return;
    }
    if (job.state === "importing") { setTimeout(() => waitForSummary(files), 3000); return; }
    sending.hidden = true;
    if (job.state !== "uploaded") { error.textContent = job.error || "The file could not be read."; return; }
    const s = job.summary;
    const fmt = (n) => n.toLocaleString("en-US");
    document.getElementById("fileName").textContent = [...files].map((f) => f.name).join(", ");
    document.getElementById("sMessages").textContent = fmt(s.messages);
    document.getElementById("sMedia").textContent = fmt(s.media_analysed ?? s.media);
    document.getElementById("sPeople").textContent = s.participants.length;
    document.getElementById("sPeriod").textContent = `${s.start} → ${s.end}`;
    form.hidden = false;
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      await api(`/api/analyses/${jobId}/start`, { method: "POST", body: new FormData(form) });
      location.href = `/analysis.html?id=${encodeURIComponent(jobId)}`;
    } catch (err) {
      error.textContent = err.message;
      button.disabled = false;
    }
  });
}

function initAnalysis() {
  const id = new URLSearchParams(location.search).get("id");
  const error = document.getElementById("error");
  const retry = document.getElementById("retry");
  if (!id) { location.href = "/upload.html"; return; }
  const base = `/api/analyses/${encodeURIComponent(id)}`;

  retry.addEventListener("click", async () => {
    retry.hidden = true;
    error.textContent = "";
    await api(`${base}/start`, { method: "POST", body: new FormData() }).catch((e) => { error.textContent = e.message; });
    poll();
  });

  function render(job) {
    const steps = job.steps;
    const current = job.state === "queued" ? -1 : steps.indexOf(job.step);
    document.getElementById("prog").innerHTML = "";
    steps.forEach((step, i) => {
      const li = document.createElement("li");
      const dot = document.createElement("span");
      dot.className = "dot";
      li.className = i < current ? "done" : i === current ? "now" : "";
      dot.textContent = i < current ? "✓" : String(i + 1);
      li.append(dot, document.createTextNode(STEP_LABELS[step] || step));
      document.getElementById("prog").append(li);
    });
    const pct = job.state === "done" ? 100 : Math.max(0, Math.round((current / steps.length) * 100));
    document.getElementById("bar").style.width = `${pct}%`;
    const title = document.getElementById("runTitle");
    if (job.state === "queued") {
      title.textContent = job.position ? `Waiting in line (${job.position} analysis ahead of yours)…` : "Waiting…";
    } else if (job.state === "failed") {
      title.textContent = "The analysis was interrupted";
      error.textContent = job.error || "";
      retry.hidden = false;
    } else {
      title.textContent = "Analysis in progress…";
    }
  }

  async function poll() {
    let job;
    try { job = await api(base); } catch (e) { error.textContent = e.message; return; }
    if (job.state === "done") {
      document.getElementById("running").hidden = true;
      document.getElementById("done").hidden = false;
      document.getElementById("pdf").href = `${base}/report.html?print=1`;
      document.getElementById("view").href = `${base}/report.html?view=1`;
      document.getElementById("html").href = `${base}/report.html`;
      return;
    }
    render(job);
    if (job.state !== "failed") setTimeout(poll, 5000);
  }
  poll();
}
