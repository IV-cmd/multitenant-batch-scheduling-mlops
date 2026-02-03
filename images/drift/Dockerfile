FROM python:3.13-slim

RUN pip install --no-cache-dir \
    evidently==0.7.23 \
    numpy==2.5.5 \
    pandas==2.3.3 \
    requests==2.34.2 \
    prometheus-client==0.27.0 \
    && useradd --uid 1000 --no-create-home app

COPY pipeline/drift.py /app/drift.py
WORKDIR /app
USER 1000
CMD ["python", "drift.py"]
