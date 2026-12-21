# slurm 21.08 (ubuntu 22.04) — the last generation that runs cleanly in
# containers without systemd. shares the exact python/torch/mlflow stack with
# the trainer image so jobs are bit-identical across schedulers.
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    munge slurmctld slurmd slurmdbd slurm-client mariadb-client \
    python3 python3-pip curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --no-create-home slurm || true \
    && useradd --create-home --uid 1000 app \
    && mkdir -p /var/spool/slurmctld /var/spool/slurmd /run/munge /var/log/slurm \
    && chown slurm:slurm /var/spool/slurmctld /var/spool/slurmd /var/log/slurm \
    && chown munge:munge /run/munge

# ubuntu 22.04 slurm reads /etc/slurm — same paths the trainer image uses.
RUN pip3 install --no-cache-dir torch==2.14.1 --index-url https://download.pytorch.org/whl/cu126 \
    && pip3 install --no-cache-dir mlflow==2.20.1 "dvc[s3]==3.58.0" numpy==1.26.4 boto3==1.35.90

COPY pipeline /app/pipeline
ENV PYTHONPATH=/app

COPY images/slurm/entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
