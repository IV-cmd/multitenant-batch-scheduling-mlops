#!/bin/bash
# slurm node bootstrap — runs inside the trainer image with slurm binaries
# injected at /opt/slurm-rt (extracted ubuntu 22.04 debs, zero duplication of
# the torch/mlflow stack). ROLE env: slurmctld | slurmdbd | slurmd
set -e
export PATH=/opt/slurm-rt/usr/sbin:/opt/slurm-rt/usr/bin:$PATH
# slurm binaries look up plugins at their compiled-in path
ln -sfn /opt/slurm-rt/usr/lib/x86_64-linux-gnu/slurm-wlm /usr/lib/x86_64-linux-gnu/slurm-wlm
# link the injected libraries system-wide so no context needs LD_LIBRARY_PATH
for lib in /opt/slurm-rt/usr/lib/x86_64-linux-gnu/*.so* /opt/slurm-rt/lib/x86_64-linux-gnu/*.so*; do
  [ -e "$lib" ] || continue
  base=$(basename "$lib")
  [ -e "/usr/lib/x86_64-linux-gnu/$base" ] || ln -s "$lib" "/usr/lib/x86_64-linux-gnu/$base"
done
ldconfig 2>/dev/null || true
# and the binaries, since slurmd execs slurmstepd at its compiled-in path
for bin in /opt/slurm-rt/usr/sbin/*; do
  base=$(basename "$bin")
  [ -e "/usr/sbin/$base" ] || ln -sf "$bin" "/usr/sbin/$base"
done
for bin in /opt/slurm-rt/usr/bin/*; do
  base=$(basename "$bin")
  [ -e "/usr/bin/$base" ] || ln -sf "$bin" "/usr/bin/$base"
done
export LD_LIBRARY_PATH=/opt/slurm-rt/usr/lib/x86_64-linux-gnu:/opt/slurm-rt/usr/lib/x86_64-linux-gnu/slurm-wlm:/opt/slurm-rt/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}

useradd --system --no-create-home --shell /bin/bash munge 2>/dev/null || true
useradd --system --no-create-home --shell /bin/bash slurm 2>/dev/null || true
mkdir -p /etc/slurm /etc/munge /run/munge /var/log/munge /var/lib/munge /var/log/slurm /run/slurm
chown munge:munge /var/lib/munge && chmod 700 /var/lib/munge
cp /shared-etc/slurm.conf /etc/slurm/slurm.conf
[ -f /shared-etc/gres.conf ] && cp /shared-etc/gres.conf /etc/slurm/gres.conf
if [ -f /shared-etc/slurmdbd.conf ]; then
  cp /shared-etc/slurmdbd.conf /etc/slurm/slurmdbd.conf && chmod 600 /etc/slurm/slurmdbd.conf && chown slurm:slurm /etc/slurm/slurmdbd.conf
fi
cp /shared-etc/munge.key /etc/munge/munge.key
chown munge:munge /etc/munge/munge.key && chmod 400 /etc/munge/munge.key
chown -R munge:munge /run/munge /var/log/munge
su -s /bin/bash munge -c /opt/slurm-rt/usr/sbin/munged

case "$ROLE" in
  slurmctld)
    mkdir -p /var/spool/slurmctld && chown slurm:slurm /var/spool/slurmctld
    exec slurmctld -D -v ;;
  slurmdbd)
    for i in $(seq 1 30); do
      (echo > /dev/tcp/mariadb/3306) >/dev/null 2>&1 && break
      sleep 2
    done
    exec slurmdbd -D -v ;;
  slurmd)
    mkdir -p /var/spool/slurmd && chown slurm:slurm /var/spool/slurmd
    exec slurmd -D -v ;;
esac
