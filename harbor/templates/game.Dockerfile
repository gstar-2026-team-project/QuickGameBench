# The game server: one game in headless Chromium, streamed as raw frames.
FROM python:3.12-slim-bookworm
# libatomic1 is needed by Playwright's bundled Node.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir numpy==2.5.5 playwright==1.65.2 starlette==1.10.0 "uvicorn[standard]==0.54.0" websockets==17.4
# Playwright's Chromium, since Google Chrome has no Linux build for ARM.
RUN playwright install --with-deps chromium
WORKDIR /srv
COPY realtime/ /srv/
EXPOSE 8000
# The task's docker-compose.yaml gives the command, with its seed.
CMD ["python", "-m", "framework.server", "--host", "0.0.0.0", "--port", "8000", "--engine-only", "--recordings", "/recordings"]
