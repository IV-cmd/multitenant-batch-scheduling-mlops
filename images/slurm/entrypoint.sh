#!/bin/bash
# role comes from the container's ROLE env: slurmctld | slurmdbd | slurmd
set -e
CONF=/etc/slurm
mkdir -p $CONF
cp /shared-etc/munge.key /etc/munge/munge.key
chown munge:munge /etc/munge/munge.key
chmod 400 /etc/munge/munge.key
cp /shared-etc/slurm.conf $CONF/slurm.conf
[ -f /shared-etc/gres.conf ] && cp /shared-etc/gres.conf $CONF/gres.conf
if [ -f /shared-etc/slurmdbd.conf ]; then
  cp /shared-etc/slurmdbd.conf $CONF/slurmdbd.conf
  chmod 600 $CONF/slurmdbd.conf
  chown slurm:slurm $CONF/slurmdbd.conf 2>/dev/null || true
fi
mkdir -p /run/munge /var/log/munge && chown -R munge:munge /run/munge /var/log/munge
# slurm 24 wants a dbus system bus for its step scopes even without systemd
mkdir -p /run/dbus && dbus-daemon --system --fork 2>/dev/null || true
su -s /bin/bash munge -c /usr/sbin/munged

case "$ROLE" in
  slurmctld)
    mkdir -p /var/spool/slurmctld && chown slurm:slurm /var/spool/slurmctld
    exec slurmctld -D -v ;;
  slurmdbd)
    until mysqladmin -h mariadb -uslurm -pslurmdbpass status >/dev/null 2>&1; do sleep 2; done
    exec slurmdbd -D -v ;;
  slurmd)
    mkdir -p /var/spool/slurmd && chown slurm:slurm /var/spool/slurmd
    exec slurmd -D -v ;;
esac
