FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY personas/ ./personas/
COPY skins/ ./skins/
COPY src/ ./src/

RUN mkdir -p /data/ai-director && chmod 777 /data/ai-director

CMD ["python", "-m", "src.main"]
