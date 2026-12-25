# dash-web — proposal 014 §6. Standard library only: the base image is the
# single thing to upgrade. Bump the tag here, then on ciri:
#   docker compose build --pull dash-web && docker compose up -d dash-web
FROM python:3.14.4-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY server.py /app/server.py

USER 1000:1000

HEALTHCHECK --interval=60s --timeout=5s --start-period=10s --retries=2 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/health', timeout=4)"]

# As PID 1, python ignores SIGTERM and docker would wait 10 s to kill it.
STOPSIGNAL SIGINT
CMD ["python", "server.py"]
