FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BARCAL_DB_PATH=/data/barcal.sqlite3

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --no-create-home --uid 10001 barcal \
    && install -d -o barcal /data

COPY barcal ./barcal
USER barcal
EXPOSE 8000
CMD ["uvicorn", "barcal.main:app", "--host", "0.0.0.0", "--port", "8000"]
