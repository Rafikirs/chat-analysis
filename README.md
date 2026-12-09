# Chat Analysis

This script runs an in-depth analysis of an exported WhatsApp conversation. It reads the messages, transcribes voice notes, describes photos and videos, computes statistics, then has Gemini write a structured report on how the conversation unfolds, the roles people play, their behaviours and how these change. Every finding in the report is backed by a dated quote, which the script checks again against the conversation. Reply times are reported as both median and mean, counting only a message sent in reply to someone else's message.

The code is in English; the generated report is in French by default (`report_language` in `config.toml`).

## How it works

| Step | What happens | Model | Paid? |
| --- | --- | --- | --- |
| 1. Import | Reads the export (.zip), extracts media, merges several exports | none | no |
| 2. Media | Voice notes transcribed with their tone, photos and videos described in context | Flash-Lite | yes, little |
| 3. Numbers | Volumes, restarts after silence, reply times, silences, who replies to whom | none | no |
| 4. Reading | The chat is read period by period, with a logbook passed from one period to the next | Flash | yes |
| 5. Portraits | One portrait per participant, then a summary of the relationships | Flash | yes |
| 6. Outline | Picks the sections that fit this particular conversation | Pro | yes |
| 7. Writing | One section at a time | Pro | yes, the most expensive |
| 8. Report | Assembly, quote check, numbers appendix | none | no |

Everything is saved as it goes in `<out>/work/`. If the script stops (network, quota), run the same command again: it resumes where it left off without paying again for what is done.

## Setup (once)

You need Python 3.11 or newer: check with `python3 --version` on macOS/Linux, or `py --version` on Windows (on Windows, use `py` wherever this README says `python` or `python3`; if Python is missing, install it with `winget install Python.Python.3.13` or from python.org with "Add python.exe to PATH" ticked).

macOS or Linux:

```bash
cd chat-analysis
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Windows (PowerShell):

```powershell
cd chat-analysis
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

If PowerShell refuses to run `Activate.ps1`, allow local scripts once with `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

### Gemini key (important for privacy)

1. Go to https://aistudio.google.com/apikey and create a key in your Google Cloud project.
2. Make sure that project has **billing enabled** (AI Studio then shows "Paid tier"). With a free key, Google may use the conversations you send to improve its products: never do that with real conversations.
3. Paste the key into `.env`: `GEMINI_API_KEY=your-key`.

Alternative: go through Vertex AI with your GCP project. Set `provider = "vertex"` and `gcp_project = "your-project"` in `config.toml`, then run `gcloud auth application-default login` once.

## Exporting a WhatsApp chat

- **iPhone**: open the chat, tap the name at the top, then "Export Chat" and "Attach Media". Save the .zip to Files or send it to yourself.
- **Android**: open the chat, ⋮ menu, "More", "Export chat", "Include media".

WhatsApp limits: roughly the last 40,000 messages per export, and media only for roughly the last 10,000. For a very long chat you can export at different times and pass every .zip to the script: it merges them and drops duplicates.

## Usage

Check once that your key and models work (free):

```bash
python -m chat_analysis exports/lea.zip --out reports/lea --check-models
```

The script also runs this check automatically before spending anything.

Then estimate the cost (nothing paid is run):

```bash
python -m chat_analysis exports/lea.zip --out reports/lea --estimate
```

Then run the full analysis (the script asks for confirmation, showing the estimated cost):

```bash
python -m chat_analysis exports/lea.zip --out reports/lea --context "Léa and I have been a couple since 2022"
```

The report lands in `reports/lea/report.html` (open it in a browser) and `report.md`. The numbers alone are in `numbers.md`. The real cost per step is printed in the terminal at the end and saved in `work/costs.json`; it is not part of the report.

Useful options:

| Option | Effect |
| --- | --- |
| `--estimate` | Shows the summary and the estimated cost, spends nothing |
| `--until metrics` | Stops after a step (`import`, `media`, `metrics`, `reading`, `portraits`, `outline`, `writing`) |
| `--no-media` | Skips photos, voice notes and videos |
| `--context "…"` | Gives the model some context (who the people are, the situation) |
| `--check-models` | Free check that the models in `config.toml` exist for your key, then stops |
| `--reimport` | Reads the exports again even if already imported |
| `--yes` | Does not ask for confirmation |

To redo a single step, delete its result in `work/` and rerun. For example, to rewrite the report with another stance: delete `work/outline.json` and `work/sections/`, change `stance` in `config.toml`, rerun.

## Settings (`config.toml`)

- `stance`: `descriptive` (describes without judging), `nuanced` (default) or `blunt` (says plainly when a behaviour is unacceptable).
- `pseudonymize = true`: the model only sees "Person A, B…" as authors; real names are put back in the report. First names mentioned inside messages stay visible.
- `[limits]`: keeps the cost under control, in this order:
  1. only the last `max_messages` messages are analysed (20,000);
  2. videos are not analysed (`analyse_videos = false`);
  3. only the most recent media are looked at: the first value of `media_steps` (1,000);
  4. if the estimate is above `max_cost_usd` ($5), the media go down step by step (1,000 → 500 → 250 → 0) and the free estimate is run again each time; if it is still above with no media, the analysis is refused with a message.
  What was set aside is listed in the report's "blind spots" note.
- `[aliases]`: merges the names of one person (unsaved number, renamed contact).
- `[models]` and `[prices]`: models used and their prices. Gemini Flash prices double on 2027-01-01: remember to update `[prices]`.
- `report_language`: `fr` or `en`. Report wording lives in `chat_analysis/i18n.py`.
- Every instruction sent to the model is in `chat_analysis/prompts.py`: that is the file to edit to change the analysis style or grid.

## Quote check

The script looks up every quote in the report inside the conversation. A quote that cannot be found is marked ⚠ in the text and listed in appendix B: the model paraphrased or invented it. A healthy report has only a few.

## Troubleshooting

- **"No message recognised"**: your phone's date format is not recognised. Share the first 5 lines of `_chat.txt` (with the text replaced) so the format can be added.
- **Day and month swapped**: set `date_order = "mdy"` or `"dmy"` in `config.toml`, then rerun with `--reimport`.
- **Error 400 "API key not valid"**: the key in `.env` is wrong.
- **Error 404 "model not found"**: a model name in `[models]` is not available for your key or API version. Run `--check-models`: it lists the models your key can use. Preview models (such as Pro) need `version = "v1beta"` in `[api]`, which is the default.
- **Error 429**: quota reached; the script waits and retries on its own. If it persists, rerun later: nothing is lost.
- **Videos over 15 MB with Vertex**: skipped in this version (they work with an AI Studio key).

## Website

The `web/` folder holds the Chat Analysis website: public pages (how it works, WhatsApp export guide) and an analysis reserved to people who have a personal access code. Each person gets their own code, so you can remove one person's access without changing the others.

Secrets never go in the code. They are read from environment variables, or from the `.env` file locally, which `.gitignore` keeps off GitHub:

| Variable | Role |
| --- | --- |
| `GEMINI_API_KEY` | Gemini key (project with billing enabled) |
| `ACCESS_CODES` | One code per person: `alice:first-code,bob:second-code`. The site refuses to start while a code is `change-me` |
| `SESSION_SECRET` | Long random string that signs the session cookie: `python -c "import secrets; print(secrets.token_hex(32))"` |
| `MAX_ANALYSES_PER_CODE` | Optional limit per code (0 = none) |
| `MAX_UPLOAD_MB`, `RETENTION_DAYS` | Upload size limit (500) and days before analyses are deleted (7) |
| `COOKIE_SECURE` | Set to 1 once the site is served over HTTPS |

Run it locally (after the setup above, with `.env` filled in):

```bash
uvicorn web.app:app --port 8000
```

Then open http://localhost:8000. To try it without spending anything, set `CHAT_ANALYSIS_FAKE_LLM=1` first.

How it works: the uploaded export is read for free and summarised; the paid analysis starts only when the person clicks "Lancer l'analyse". Analyses run one at a time, in the background. The uploaded conversation is deleted as soon as the report is ready, and the report after `RETENTION_DAYS`. A person only sees their own analyses. After 10 wrong codes in 15 minutes, an address is blocked for 15 minutes.

The `Dockerfile` builds the site for Google Cloud Run: see "Putting the site online" below.

## Putting the site online (Google Cloud Run)

Cloud Run runs the `Dockerfile` and costs close to nothing for a small private site: it scales to zero when nobody uses it, and its monthly free tier covers dozens of analyses. The real cost is Gemini (about $1.50 per analysis of 10,000 messages).

The settings that matter, and why:

| Setting | Why |
| --- | --- |
| `--no-cpu-throttling` | The analysis keeps running in the background after the upload request ends |
| `--max-instances 1` | One analysis at a time; the queue and the usage counters live in one process |
| `--use-http2` | Without it, Cloud Run refuses uploads larger than 32 MB (a WhatsApp export with media is larger) |
| Cloud Storage volume on `/data` | Cloud Run's own disk is wiped when the instance stops; uploads and reports must survive |
| Secret Manager for the 3 secrets | Keys and codes never appear in the image, the repository or the deploy command |
| `MAX_UPLOAD_MB=2048`, `--cpu 2 --memory 8Gi` | A WhatsApp export with media easily reaches 1 to 2 GB. Without `UPLOAD_BUCKET` (below), Cloud Run keeps uploads in memory while they arrive |

If an instance is stopped while an analysis is running (nobody has the page open), the analysis resumes the next time someone opens the site, without paying twice for finished steps.

Steps, from Google Cloud Shell (the terminal in the Cloud Console, with `gcloud` and `git` already installed). Replace `PROJECT` and `BUCKET` (the bucket name must be unique worldwide):

```bash
gcloud config set project PROJECT
gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com artifactregistry.googleapis.com
gcloud storage buckets create gs://BUCKET --location europe-west1

# the three secrets (type or paste the values; they are not kept in the shell history)
read -rsp "Gemini key: " V; printf %s "$V" | gcloud secrets create gemini-key --data-file=-
read -rsp "Access codes (name:code,name2:code2): " V; printf %s "$V" | gcloud secrets create access-codes --data-file=-
python3 -c "import secrets; print(secrets.token_hex(32), end='')" | gcloud secrets create session-secret --data-file=-

# allow the service to read the secrets and use the bucket
SA=$(gcloud projects describe PROJECT --format='value(projectNumber)')-compute@developer.gserviceaccount.com
for S in gemini-key access-codes session-secret; do gcloud secrets add-iam-policy-binding $S --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor; done
gcloud storage buckets add-iam-policy-binding gs://BUCKET --member=serviceAccount:$SA --role=roles/storage.objectUser

git clone https://github.com/Rafikirs/chat-analysis && cd chat-analysis
gcloud run deploy chat-analysis --source . --region europe-west1 --allow-unauthenticated \
  --no-cpu-throttling --max-instances 1 --min-instances 0 --cpu 2 --memory 8Gi --timeout 3600 --use-http2 \
  --add-volume name=data,type=cloud-storage,bucket=BUCKET --add-volume-mount volume=data,mount-path=/data \
  --set-secrets GEMINI_API_KEY=gemini-key:latest,ACCESS_CODES=access-codes:latest,SESSION_SECRET=session-secret:latest \
  --set-env-vars COOKIE_SECURE=1,MAX_UPLOAD_MB=2048,MAX_ANALYSES_PER_CODE=3
```

The last command prints the public address (`https://chat-analysis-….run.app`). To change a code, create a new version of the `access-codes` secret and deploy again. Before opening the site to anyone, set a budget alert (Billing, Budgets & alerts) and a spending cap on the Gemini key (aistudio.google.com/spend).

### Direct uploads and a short address (Firebase Hosting)

Firebase Hosting gives the site a free address such as `https://NAME.web.app` and forwards every request to Cloud Run (`firebase.json`). It refuses requests larger than 32 MB, so with `UPLOAD_BUCKET` set the browser sends the export straight to the Cloud Storage bucket through a temporary signed link (`/api/uploads/new`, then `/api/uploads/{id}/done`); the file appears on the `/data` volume and is read from there. Firebase Hosting only passes the cookie named `__session` to Cloud Run, which is why the session cookie has that name.

From Cloud Shell, in the `chat-analysis` folder (replace `NAME` with the address you want; it must be free worldwide):

```bash
PROJECT=$(gcloud config get-value project)
BUCKET=YOUR-BUCKET
SA=$(gcloud projects describe $PROJECT --format='value(projectNumber)')-compute@developer.gserviceaccount.com

# the service signs upload links with its own identity, and the browser may write to the bucket
gcloud services enable iamcredentials.googleapis.com firebasehosting.googleapis.com
gcloud iam service-accounts add-iam-policy-binding $SA --member=serviceAccount:$SA --role=roles/iam.serviceAccountTokenCreator
gcloud storage buckets update gs://$BUCKET --cors-file=deploy/cors.json
gcloud run deploy chat-analysis --source . --region europe-west1 --update-env-vars UPLOAD_BUCKET=$BUCKET

# Firebase Hosting in front of Cloud Run
firebase login --no-localhost
firebase projects:addfirebase $PROJECT
firebase hosting:sites:create NAME --project $PROJECT
firebase target:apply hosting main NAME --project $PROJECT
firebase deploy --only hosting --project $PROJECT
```

The site is then at `https://NAME.web.app`. After a later code change, `gcloud run deploy …` is enough: Firebase keeps forwarding to the new version.

## Testing with no key and no cost

```bash
pip install pytest
python -m pytest -q tests
```

The tests run the whole pipeline on a fake chat with a fake model (`CHAT_ANALYSIS_FAKE_LLM=1`). To build a test chat: `python tests/factory.py exports/`.

## Code map

| File | Role |
| --- | --- |
| `chat_analysis/whatsapp.py` | WhatsApp export parser (Android/iPhone, French/English) |
| `chat_analysis/model.py` | Common message format and its text rendering for the model |
| `chat_analysis/media.py` | Media to text, with cache |
| `chat_analysis/metrics.py` | Numbers computed with pandas |
| `chat_analysis/periods.py` | Splitting into reading periods |
| `chat_analysis/passes.py` | Reading, portraits, dynamics, outline, writing |
| `chat_analysis/prompts.py` | Every instruction sent to the model |
| `chat_analysis/report.py` | Assembly, quote check, HTML |
| `chat_analysis/estimate.py` | Cost estimate before running |
| `chat_analysis/limits.py` | Cost limits: last messages, media steps, $5 cap |
| `chat_analysis/llm.py` | Gemini calls, retries, cost tracking, fake model |
| `chat_analysis/i18n.py` | Report wording (French, English) |
| `chat_analysis/pipeline.py` | The paid steps, from media to report (shared by the command line and the site) |
| `chat_analysis/cli.py` | Command line |
| `web/app.py` | Website server: access codes, upload, background analyses, downloads |
| `web/static/` | Website pages (HTML, CSS, JavaScript, no build step) |
