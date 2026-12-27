FROM python:3.12-slim

WORKDIR /app

# Local embeddings pull in PyTorch, which takes the image from ~0.9 GB to
# ~2.2 GB on disk and needs ~0.5 GB more memory. The default build is
# therefore the light one, which needs an LLM API key. Build with
#   --build-arg LOCAL_EMBEDDINGS=true
# for a self-contained image that runs with no key (it downloads a ~90 MB
# model on first start).
ARG LOCAL_EMBEDDINGS=false

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt backend/requirements-local.txt ./backend/
# CPU-only PyTorch first: the default Linux wheel also installs ~3 GB of
# NVIDIA CUDA libraries that a server without a GPU never loads.
RUN if [ "$LOCAL_EMBEDDINGS" = "true" ]; then \
        pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
        && pip install --no-cache-dir -r backend/requirements-local.txt; \
    else \
        pip install --no-cache-dir -r backend/requirements.txt; \
    fi

COPY backend/ ./backend/
COPY frontend/ ./frontend/
# The seed portfolio. Without it a fresh container falls back to the built-in
# defaults and loses the levels, questions, and branding you configured here.
COPY config/ ./config/
# Documents that ship with the site, indexed at every start (content/README.md).
COPY content/ ./content/
COPY .env.example ./.env.example

# Data lives on a mounted volume; create the directories so a first boot with
# an empty mount doesn't have to.
RUN mkdir -p backend/data/uploads backend/data/chroma \
             backend/data/portfolio backend/data/profile

ENV PYTHONPATH=/app/backend \
    ANONYMIZED_TELEMETRY=False

EXPOSE 8000

# Marks the container unhealthy when the app stops serving or cannot answer
# questions (/api/v1/health returns 503). Probes the same port the server
# listens on, so it stays right on hosts that assign one.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('PORT', '8000'), timeout=4)"

# Hosts such as Render assign the port in $PORT; 8000 everywhere else.
# Shell form so the variable expands; exec keeps uvicorn as PID 1 for signals.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
