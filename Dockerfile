FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 DB_PATH=/data/sessions.db

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
# Run as an ordinary user; /data holds the SQLite file and should be a volume
RUN useradd --create-home app && mkdir /data && chown app /data
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=4)"

# Keep one worker: the rate limiter and call histories live in memory
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
