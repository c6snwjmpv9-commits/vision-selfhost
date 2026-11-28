FROM node:22-alpine AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build
FROM python:3.13-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libseccomp2 ffmpeg && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 assistant
COPY backend backend
COPY integrations integrations
COPY --from=ui /ui/dist frontend/dist
COPY fixtures fixtures
COPY prompts prompts
COPY migrations migrations
COPY alembic.ini .
ARG INSTALL_WHATSAPP=0
RUN install -d -m 0700 -o assistant -g assistant /var/lib/vision-device && \
    if [ "$INSTALL_WHATSAPP" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libmagic1 && \
      rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir --target /opt/vision-whatsapp neonize==0.12.4; \
    fi
USER assistant
CMD ["uvicorn","backend.api:app","--host","0.0.0.0","--port","8765","--no-access-log"]
