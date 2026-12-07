# Image for the website (e.g. Google Cloud Run). Secrets are passed as environment variables, never baked in.
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY chat_analysis ./chat_analysis
COPY web ./web
COPY config.toml .
ENV DATA_DIR=/data PORT=8080
CMD ["sh", "-c", "uvicorn web.app:app --host 0.0.0.0 --port ${PORT}"]
