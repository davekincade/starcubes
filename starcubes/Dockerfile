FROM python:3.13-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY starcubes/ starcubes/
COPY viz/ viz/

# Data directory for SQLite DB and Fernet key
RUN mkdir -p /app/data

EXPOSE 8090

# Environment variables (override via docker-compose or -e flags)
ENV STARCUBES_ACCESS_CODE=letmein
ENV STARCUBES_ADMIN_CODE=
ENV STARCUBES_SECRET_KEY=starcubes-change-this-in-production
ENV STARCUBES_TIMEZONE=UTC
ENV STARCUBES_DATA_DIR=/app/data
ENV STARCUBES_VIZ_DIR=/app/viz

CMD ["uvicorn", "starcubes.server.app:app", "--host", "0.0.0.0", "--port", "8090"]
