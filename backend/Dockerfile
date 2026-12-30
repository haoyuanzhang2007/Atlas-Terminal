FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 10001 -m atlas && install -d -o atlas /state

# Keep the report dependencies independent of application code and release IDs.
FROM base AS digest
RUN apt-get update && apt-get install -y --no-install-recommends fonts-wqy-microhei && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir holidays==0.85 reportlab==4.4.4
COPY atlas atlas
USER atlas
CMD ["python","-m","atlas.digest_worker"]

FROM base AS api
COPY atlas atlas
USER atlas
CMD ["uvicorn","atlas.api:app","--host","0.0.0.0","--port","8000","--no-access-log"]
