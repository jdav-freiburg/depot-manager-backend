FROM python:3.13-alpine

WORKDIR /app
RUN pip install --no-cache-dir fastapi==0.129.0 uvicorn==0.34.3 authlib==1.6.8
COPY app.py .

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
