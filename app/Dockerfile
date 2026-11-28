FROM python:3.13-slim
WORKDIR /app
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-lock.txt
COPY *.py *.sql *.html ./
USER 65532:65532
CMD ["uvicorn","web:api","--host","0.0.0.0","--port","8080"]
