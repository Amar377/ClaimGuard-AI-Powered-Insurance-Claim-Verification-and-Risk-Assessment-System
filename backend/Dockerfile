FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./alembic.ini
RUN groupadd --system --gid 10001 claimguard \
    && useradd --system --uid 10001 --gid claimguard --home-dir /app --no-create-home claimguard \
    && mkdir -p /app/uploads \
    && chown -R 10001:10001 /app/uploads
USER 10001:10001
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["sh","-c","alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
