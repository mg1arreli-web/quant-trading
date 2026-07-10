FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml uv.lock LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir uv && uv sync --frozen --no-dev --no-editable

ENV PATH="/app/.venv/bin:${PATH}"

# V1.1 deliberately starts no scheduler and submits no orders.
CMD ["quant", "--help"]
