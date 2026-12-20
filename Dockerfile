FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir .

ENV AGENTOPS_DB=/data/traces.db
EXPOSE 8765

CMD ["agentops", "serve", "--host", "0.0.0.0", "--port", "8765", "--db", "/data/traces.db"]
