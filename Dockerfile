FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir .

ENV AGENTOPS_DB=/data/traces.db
EXPOSE 8765

# The container binds 0.0.0.0, so AGENTOPS_API_TOKEN should be set for any
# deployment that is reachable beyond localhost. Compose publishes the port
# on 127.0.0.1 by default.
CMD ["agentops", "serve", "--host", "0.0.0.0", "--port", "8765", "--db", "/data/traces.db"]
