# HW9 web server image: Python + the Google Cloud libraries + server.py, listening on port 8080.
# Built by Cloud Build (see deploy.sh):  gcloud builds submit hw9 --tag <Artifact Registry image>
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
ENV PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
USER nobody
CMD ["python", "server.py"]
