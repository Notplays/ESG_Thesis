# Sandbox execution image. Fase 3 (IMPLEMENTATION_PLAN.md), proposta §5.13.
# Build: `make sandbox-image` (docker build -t esg-gpt-sandbox deploy/sandbox).
#
# pandas is baked in on purpose: the container runs with --network none
# (src/tools/sandbox.py), so nothing can be installed at execution time.
FROM python:3.12-slim
RUN pip install --no-cache-dir "pandas>=2.2"
COPY run.py /sandbox/run.py
