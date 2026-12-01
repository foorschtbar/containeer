FROM python:3.15-slim

# The source label links the package on ghcr.io to the GitHub repository, so
# it shows up on the repo page and inherits its visibility.
LABEL org.opencontainers.image.source="https://github.com/foorschtbar/containeer" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.description="Lightweight Docker watcher: a Telegram message about new, missing and crash-looping containers, only when something changed"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=UTC

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# The state file (last known container list, crash log) lives here.
VOLUME /data

# Runs as root so it can read the Docker socket, whatever group owns it.
# See README.md for running it behind a socket proxy instead.
ENTRYPOINT ["python", "-m", "app"]
