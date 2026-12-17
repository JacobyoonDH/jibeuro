# Python API + 화면을 한 컨테이너로 (Render, Fly.io, Cloud Run 등) — FastAPI + Uvicorn
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PYTHONUNBUFFERED=1 PORT=8765
EXPOSE 8765
CMD ["sh", "-c", "uvicorn jibeuro.asgi:app --host 0.0.0.0 --port ${PORT}"]
