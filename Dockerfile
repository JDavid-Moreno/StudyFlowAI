# StudyFlow AI en una sola imagen: la API (FastAPI) sirve también el front compilado, en la misma dirección.
# Construir:  docker build -t studyflow .
# Correr:     ver README, sección Despliegue.

# --- Etapa 1: compilar el front -------------------------------------------------------------------
FROM node:22-alpine AS front
WORKDIR /front
COPY front/package.json front/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY front/ ./
# "/" = la API está en la misma dirección que la página (real.ts quita la barra final)
ENV VITE_API_URL=/
RUN npm run build

# --- Etapa 2: la API ------------------------------------------------------------------------------
FROM python:3.12-slim AS app

# tzdata: la API trabaja en hora de Bogotá (zoneinfo)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app
# Primero solo las dependencias de producción (sin pytest, pandas ni TensorFlow), para aprovechar la caché
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-default-groups --no-install-project
COPY studyflow/ studyflow/
COPY modelos/ modelos/
RUN uv sync --frozen --no-default-groups

COPY --from=front /front/dist /app/front

# Usuario sin privilegios; /datos es donde vive la base (en Azure, el volumen de Azure Files)
RUN useradd --uid 1000 --create-home studyflow \
    && mkdir -p /datos \
    && chown studyflow:studyflow /datos
USER studyflow

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    STUDYFLOW_FRONT=/app/front \
    STUDYFLOW_DB=/datos/studyflow.db \
    STUDYFLOW_TZ=America/Bogota

VOLUME ["/datos"]
EXPOSE 8000

# Un solo proceso (los límites viven en memoria). --proxy-headers: detrás del proxy de Azure,
# la IP del estudiante llega en X-Forwarded-For y el límite de estudiantes nuevos por IP la necesita.
CMD ["uvicorn", "studyflow.api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
