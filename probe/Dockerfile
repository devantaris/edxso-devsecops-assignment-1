FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --system probeuser && useradd --system --gid probeuser probeuser
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY probe.py .

RUN chown -R probeuser:probeuser /app
USER probeuser

EXPOSE 9102
CMD ["python", "probe.py"]
