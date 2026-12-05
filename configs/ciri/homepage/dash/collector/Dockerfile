# dash-collector — proposal 014. Standard library only: the base image is the
# single thing to upgrade. Bump the tag here, then on ciri:
#   docker compose build --pull dash-collector && docker compose up -d dash-collector
#   docker compose exec dash-collector python -m dash check
FROM python:3.14.4-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY dash /app/dash

# uid 1000 = ciri on the host, the same uid OliveTin writes results/ with.
USER 1000:1000

# Healthy while perf.json keeps being rewritten (the 15 s sources). Docker's
# health shows up on the page's own status dots and in `docker ps`.
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s --retries=2 \
  CMD ["python", "-c", "import os,sys,time; sys.exit(0 if time.time() - os.path.getmtime('/out/perf.json') < 120 else 1)"]

CMD ["python", "-m", "dash", "run"]
