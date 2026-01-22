FROM python:3.13-slim

COPY api/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    && useradd --uid 1000 --no-create-home app

COPY api/submit /app/submit
WORKDIR /app
USER 1000
CMD ["uvicorn", "submit.main:app", "--host", "0.0.0.0", "--port", "8000"]
