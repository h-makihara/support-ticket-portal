FROM python:3.12.16-slim

# Install uv for fast dependency resolution
RUN pip install --no-cache-dir uv==0.13.13

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

COPY backend ./backend
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000", "--log-level", "debug"]
