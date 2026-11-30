FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY knowledge knowledge
COPY engine engine
COPY api api
COPY evals evals
RUN pip install --no-cache-dir ".[postgres]" \
 && python -c "from knowledge.oscal import load_catalog, load_baseline; load_catalog(); [load_baseline(l) for l in ('moderate','high')]"
RUN useradd --system --uid 10001 app && chown -R app /app
USER app
ENV DATABASE_URL=sqlite:////app/.runs/engine.db
EXPOSE 8000
CMD ["uvicorn", "api.app:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]
