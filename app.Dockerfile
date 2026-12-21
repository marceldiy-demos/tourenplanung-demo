# app.Dockerfile – Python-Container für alle Agenten + Orchestrator.
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1

# Nur requirements zuerst → Layer-Cache für schnelle Rebuilds.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Code (im Dev via Bind-Mount überlagert; COPY macht das Image für Windows autark).
COPY . .

CMD ["python", "orchestrator/run_pipeline.py"]
