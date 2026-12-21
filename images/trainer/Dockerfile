FROM python:3.13-slim

COPY pipeline/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cu126 torch==2.14.1 \
    && pip install --no-cache-dir -r /tmp/requirements.txt \
    && useradd --create-home --uid 1000 app \
    && mkdir /work && chown app /work

COPY pipeline /app/pipeline
ENV PYTHONPATH=/app
USER 1000
WORKDIR /work
