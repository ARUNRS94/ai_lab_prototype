# Air-gapped build: base image is pulled from the internal registry mirror
# (e.g. Azure Container Registry on Azure Local / Harbor), never from the internet.
ARG BASE=registry.ailab.internal/python:3.12-slim
FROM ${BASE}
WORKDIR /app
COPY ailab ./ailab
COPY plugins ./plugins
COPY main.py config.json ./
# no pip install: the prototype uses only the Python standard library
RUN useradd -r -u 10001 ailab && chown -R ailab /app
USER 10001
EXPOSE 8080
CMD ["python", "-c", "from ailab.server import make_handler; from ailab.platform import Platform; from http.server import ThreadingHTTPServer; ThreadingHTTPServer(('0.0.0.0', 8080), make_handler(Platform())).serve_forever()"]
