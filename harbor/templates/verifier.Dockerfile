# The verifier's own container: plain Python and the grading script, with no game and no solver.
# Harbor copies the game server's recordings in at /recordings before running /tests/test.sh.
FROM python:3.12-slim-bookworm
COPY test.sh verify.py /tests/
