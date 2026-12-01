FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY knowledge knowledge
COPY engine engine
COPY api api
COPY evals evals
RUN pip install --no-cache-dir ".[postgres]" \
 && python -c "from knowledge.oscal import load_catalog, load_baseline; load_catalog(); [load_baseline(l) for l in ('moderate','high')]"
RUN useradd --system --uid 10001 app && mkdir -p /app/.runs && chown -R app /app/.runs
# code stays root-owned and read-only to the app user; only .runs is writable
USER app
ENV DATABASE_URL=sqlite:////app/.runs/engine.db \
    LOG_FORMAT=json \
    PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=2).status != 200)"
CMD ["uvicorn", "api.app:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]
