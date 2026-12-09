FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BIND_HOST=0.0.0.0
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY agenttoilet ./agenttoilet
USER 65534:65534
EXPOSE 8000
CMD ["python", "-m", "agenttoilet"]
