# Sandbox execution image. Fase 3 (IMPLEMENTATION_PLAN.md), proposta §5.13.
# Build: `make sandbox-image` (docker build -t esg-gpt-sandbox deploy/sandbox).
#
# pandas is baked in on purpose: the container runs with --network none
# (src/tools/sandbox.py), so nothing can be installed at execution time.
FROM python:3.12-slim
# Pinned to the uv.lock version: an unpinned rebuild pulled pandas 3.1 and changed
# what generated code may call (applymap is gone). Bump both together.
RUN pip install --no-cache-dir "pandas==3.0.3"
COPY run.py /sandbox/run.py
