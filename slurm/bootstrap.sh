#!/bin/bash
# one-time slurm cluster bootstrap: wait for the controller, register the
# cluster in accounting, create the tenant accounts and the submitter user.
# fairshare only means something once accounts exist with different shares.
set -e

echo "waiting for slurmctld..."
for i in $(seq 1 60); do
  if docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/scontrol ping 2>/dev/null | grep -q "UP"; then break; fi
  sleep 2
done
docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/scontrol ping

docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/sacctmgr -i add cluster slurm-lab 2>/dev/null || true
# shares mirror the kueue tenant quotas: research is the biggest tenant
docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/sacctmgr -i add account research fairshare=50 2>/dev/null || true
docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/sacctmgr -i add account training fairshare=30 2>/dev/null || true
docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/sacctmgr -i add account inference fairshare=20 2>/dev/null || true
for acct in research training inference; do
  docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/sacctmgr -i add user app account=$acct 2>/dev/null || true
done

echo "nodes:"
docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/sinfo
echo "accounts:"
docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/sacctmgr show associations format=cluster,account,user,fairshare -s 2>/dev/null | head -8
