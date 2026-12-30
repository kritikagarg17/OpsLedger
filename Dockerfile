FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
COPY policies/ policies/
COPY --from=web /web/dist frontend/dist
CMD gunicorn app.main:app --bind 0.0.0.0:${PORT:-8000} --workers 1 --threads 16 --timeout 120
