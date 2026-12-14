# Air-gapped build: in the data centre, BASE comes from the internal registry and
# pip installs from an internal mirror or a wheelhouse (pip download -r requirements.txt).
ARG BASE=python:3.12-slim
FROM ${BASE}
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY ailab ./ailab
COPY plugins ./plugins
COPY data ./data
COPY web ./web
COPY main.py config.json ./
RUN useradd -r -u 10001 ailab && chown -R ailab /app
USER 10001
ENV HOST=0.0.0.0 PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "main.py", "serve"]
