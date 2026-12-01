FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DTC_HOST=0.0.0.0 \
    DTC_PORT=8000

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY vision ./vision
COPY dashboard ./dashboard

RUN mkdir -p /app/data
VOLUME ["/app/data"]
EXPOSE 8000

CMD ["sh", "-c", "python -m uvicorn app.main:app --host ${DTC_HOST} --port ${DTC_PORT}"]
