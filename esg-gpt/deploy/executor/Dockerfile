# Sandbox executor (ADR 401). Python standard library + the static docker CLI;
# nothing else, because this is the one container holding the Docker socket.
FROM docker:27.5-cli AS cli

FROM python:3.12-slim
COPY --from=cli /usr/local/bin/docker /usr/local/bin/docker
COPY executor.py /executor/executor.py
EXPOSE 8100
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=2)"]
CMD ["python", "-u", "/executor/executor.py"]
