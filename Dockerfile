# Stage 1: Build environment
FROM python:3.14-trixie AS builder

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv

# Set work directory
WORKDIR /app

# Install Python dependencies
COPY phasesix/pyproject.toml /app/
COPY phasesix/uv.lock /app/
# The prod extra builds psycopg's C implementation against the system libpq
# (this image has the compiler and libpq-dev).
RUN uv sync --frozen --no-dev --extra prod

ARG GIT_COMMIT_HASH
RUN echo $GIT_COMMIT_HASH > /app/git_commit_hash.txt

# Stage 2: Production environment
FROM python:3.14-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install system dependencies
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
    curl libpq5 libpango-1.0-0 libpangoft2-1.0-0 libmagic1 poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# Set work directory
WORKDIR /app

# Copy project files
COPY --from=builder /app/.venv/ /app/.venv/
COPY --from=builder /app/uv.lock /app/
COPY phasesix/ /app/
COPY entrypoints/ /app/
COPY --from=builder /app/git_commit_hash.txt /app/

# Expose port
EXPOSE 4444

# Run Django server
CMD ["/app/.venv/bin/hypercorn", "-c", "hypercorn.toml", "-w", "5", "-b", "0.0.0.0:4444", "phasesix.asgi:application"]
