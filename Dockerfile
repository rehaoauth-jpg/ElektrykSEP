# ==========================================
# Stage 1: Build dependencies in a virtual environment
# ==========================================
FROM python:3.12-slim AS builder

WORKDIR /build

# Create virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install python dependencies
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade "pip>=26.2" "setuptools>=84.1.0" && \
    pip install --no-cache-dir --require-hashes -r requirements.txt

# ==========================================
# Stage 2: Minimal, secure runtime container
# ==========================================
FROM python:3.12-slim AS runner

WORKDIR /app

# Install curl for container health check
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080

# Create non-root system user 'appuser'
RUN groupadd -g 10001 appuser && \
    useradd -u 10001 -g appuser -s /sbin/nologin -d /app appuser

# Copy application source code and assets as root:root (read-only for appuser)
COPY --chown=root:root backend/ ./backend/
COPY --chown=root:root data/ ./data/
COPY --chown=root:root static/ ./static/
COPY --chown=root:root requirements.txt ./

# Keep code/static/seed root-owned (0755/0644) and grant appuser write access only to /app/data (0750)
RUN mkdir -p /app/data && \
    chown -R root:root /app/backend /app/static /app/data /app/requirements.txt && \
    find /app/backend /app/static -type d -exec chmod 0755 {} + && \
    find /app/backend /app/static -type f -exec chmod 0644 {} + && \
    chmod 0644 /app/requirements.txt && \
    chown appuser:appuser /app/data && \
    chmod 0750 /app/data && \
    if [ -f /app/data/questions.json ]; then chown root:root /app/data/questions.json && chmod 0644 /app/data/questions.json; fi

# Switch to non-root user
USER appuser

# Expose configurable HTTP port
EXPOSE ${PORT:-8080}

# Healthcheck checking /api/health
HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
    CMD curl -f "http://localhost:${PORT:-8080}/api/health" || exit 1

# Start the application behind a reverse proxy (never trust wildcard '*' forwarded IPs by default)
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port \"${PORT:-8080}\" --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
