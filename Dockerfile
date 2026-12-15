FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot.py ./
COPY vera ./vera
ENV PORT=8080
EXPOSE 8080
# One worker only: state is in memory.
CMD uvicorn bot:app --host 0.0.0.0 --port ${PORT} --workers 1
