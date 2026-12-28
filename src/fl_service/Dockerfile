FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ml ./src/ml
COPY src/fl_service ./src/fl_service

ENV FL_SERVICE_HOST=0.0.0.0
ENV FL_SERVICE_PORT=8085
ENV FL_STATE_DB=/app/data/fl_jobs.db
ENV FL_ARTIFACT_DIR=/app/data/artifacts/fl_runs
ENV FL_ML_DIR=/app/src/ml
ENV FL_DEFAULT_STRATEGY=SecAggPlus
ENV FL_SECAGG_NUM_SHARES=3
ENV FL_SECAGG_RECONSTRUCTION_THRESHOLD=2

EXPOSE 8085
CMD ["python", "src/fl_service/server.py"]
