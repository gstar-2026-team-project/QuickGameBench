# Where the solver runs. It has the client, framework/, with its dependencies, but no browser and no game:
# it reaches the game only through the server at http://game:8000.
FROM python:3.12-slim-bookworm
RUN pip install --no-cache-dir numpy==2.5.5 playwright==1.65.2 starlette==1.10.0 "uvicorn[standard]==0.54.0" websockets==17.4
WORKDIR /app
# The client, so any agent can play from the instruction alone: `from framework.client import RemoteSession`.
COPY framework/ /app/framework/
ENV PYTHONPATH=/app
