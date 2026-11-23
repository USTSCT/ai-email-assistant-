FROM python:3.12-slim
WORKDIR /app
COPY api ./api
COPY web ./web
COPY scripts ./scripts
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "api/app.py"]
