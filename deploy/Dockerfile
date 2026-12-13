FROM python:3.12-slim

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git curl \
    && rm -rf /var/lib/apt/lists/*

COPY core ./core
COPY server ./server
COPY workspace-template ./workspace-template
COPY data ./data
COPY pyproject.toml README.md LICENSE ./
RUN pip install --no-cache-dir .

ENV KINDART_HOME=/data PYTHONUNBUFFERED=1 PYTHONUTF8=1
EXPOSE 8899
CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8899"]
