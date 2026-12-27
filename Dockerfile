FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SKIP_VENDOR_LIB=1 \
    HOST=0.0.0.0 \
    PORT=8727 \
    ABH_DATA=/data \
    CERT_FONT=/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf

# FreeType/serif font for PDF certificates + sqlite3 for maintenance/backups
RUN apt-get update && apt-get install -y --no-install-recommends \
      fonts-liberation \
      sqlite3 \
    && rm -rf /var/lib/apt/lists/*

# Fixed UID/GID 1000 so host bind-mount /opt/abhinava/data matches cleanly
RUN groupadd -g 1000 appgroup && useradd -u 1000 -g appgroup -m -s /usr/sbin/nologin appuser

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY portal.py index.html jsQR.js logo.png banner.png logo.webp banner.webp Roster-template.csv ./

RUN mkdir -p /data && chown -R appuser:appgroup /app /data

USER appuser

EXPOSE 8727

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8727/health', timeout=4)"

CMD ["python", "portal.py", "--quiet"]
