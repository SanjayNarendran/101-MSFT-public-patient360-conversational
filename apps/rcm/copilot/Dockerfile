# Shared Copilot relay for the Fabric apps healthcare-dqm and healthcare-rcm (apps/rcm/copilot/server.py with RELAY=1).
# Build context: apps/ (filtered by apps/.dockerignore so only the two apps' copilot code and DuckDB files upload).
# Layout in the image mirrors the repository: /app/dqm/copilot, /app/dqm/data, /app/rcm/copilot, /app/rcm/data.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONNOUSERSITE=1 \
    COPILOT_CLI_EXTRACT_DIR=/opt/copilot-runtime \
    COPILOT_WORK_DIR=/home/relay/work \
    RELAY=1 \
    PORT=8080

RUN useradd --create-home --uid 10001 relay
WORKDIR /app
COPY rcm/copilot/requirements.txt rcm/copilot/requirements.txt
RUN pip install --no-cache-dir -r rcm/copilot/requirements.txt \
    && python -m copilot download-runtime \
    && chown -R relay /opt/copilot-runtime

COPY dqm/copilot/tools.py dqm/copilot/rules.py dqm/copilot/
COPY dqm/data/dqm.duckdb dqm/data/dqm.duckdb
COPY rcm/copilot/server.py rcm/copilot/tools.py rcm/copilot/rules.py rcm/copilot/explore_api.py rcm/copilot/
COPY rcm/data/rcm.duckdb rcm/data/rcm.duckdb

USER relay
EXPOSE 8080
CMD ["python", "rcm/copilot/server.py"]
