FROM python:3.12.13-slim-bookworm@sha256:8a7e7cc04fd3e2bd787f7f24e22d5d119aa590d429b50c95dfe12b3abe52f48b

WORKDIR /app

COPY pyproject.toml uv.lock LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir uv==0.11.28 \
    && uv lock --check \
    && uv sync --frozen --no-dev --no-editable

ENV PATH="/app/.venv/bin:${PATH}"

# V1.2 deliberately starts no scheduler and submits no orders.
CMD ["quant", "--help"]
