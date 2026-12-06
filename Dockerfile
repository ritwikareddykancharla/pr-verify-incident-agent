FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY benchmarks ./benchmarks
COPY data ./data
COPY docs ./docs
COPY web ./web
COPY pyproject.toml ./pyproject.toml

ENV PYTHONUNBUFFERED=1
ENV USE_LIVE_BEDROCK=0
ENV AWS_REGION=us-west-2

EXPOSE 8000

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
