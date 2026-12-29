# Website: built once, then only the finished files are kept.
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Server: FastAPI serves both the API and the website.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SITE_DIR=/srv/site MPLCONFIGDIR=/tmp HOME=/tmp
WORKDIR /srv
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=web /web/dist ./site
RUN useradd --no-create-home runner
USER runner
# Cloud Run chooses the port and passes it in PORT.
CMD ["sh", "-c", "exec uvicorn app.server:site --host 0.0.0.0 --port ${PORT:-8080}"]
