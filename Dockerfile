FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py index.html ./
USER 65534:65534
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "app.py"]
