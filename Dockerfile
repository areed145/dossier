FROM python:3.13-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
# The extras from pyproject.toml. Without `scan` the image is 400 MB smaller, and Dossier says of a scan that it can't read it.
ARG EXTRAS=mcp,postgres,scan
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[$EXTRAS]" && useradd --system --home /var/lib/dossier dossier && mkdir -p /var/lib/dossier /etc/dossier \
    && chown dossier /var/lib/dossier
USER dossier
ENV DOSSIER_CONFIG=/etc/dossier/dossier.yaml DOSSIER_STORE=sqlite:////var/lib/dossier/dossier.db DOSSIER_FILES=/var/lib/dossier/files PYTHONUNBUFFERED=1
EXPOSE 8106
VOLUME ["/var/lib/dossier"]
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8106/healthz')"
CMD ["dossier", "serve"]
