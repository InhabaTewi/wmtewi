FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md alembic.ini ./
COPY apps ./apps
COPY packages ./packages
COPY migrations ./migrations

RUN python -m pip install --no-cache-dir .

EXPOSE 8080

CMD ["uvicorn", "apps.control_api.main:app", "--host", "0.0.0.0", "--port", "8080"]
