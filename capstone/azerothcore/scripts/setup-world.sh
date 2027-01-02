#!/bin/bash
# Runs as root on the world VM through a managed Run Command (../bicep/main.bicep), and may run again.
# Input: COMPOSE_B64, LOGIN_PASSWORD, AUTH_IP, WORLD_IP, PUBLIC_IP. Never add 'set -x': it prints the password.
set -euo pipefail

stop() { echo "[ERROR] $1" >&2; exit 1; }

# --- Data disk of Lab 3.2 (LUN 0) at /data ---
# Empty: no partition, no known signature, and only zeros in 256 samples of 1 MiB spread over the disk.
# shortcut: samples, because reading 64 GB takes about 20 minutes on this disk type.
is_empty() {
    local names signature size step i bytes
    names=$(lsblk -nro NAME "$1") || stop "The data disk $1 cannot be inspected."
    signature=$(wipefs -n "$1") || stop "The data disk $1 cannot be inspected."
    size=$(blockdev --getsize64 "$1") || stop "The data disk $1 cannot be inspected."
    [ "$(wc -l <<<"$names")" -eq 1 ] && [ -z "$signature" ] || return 1
    step=$((size / 1048576 / 256))
    for i in $(seq 0 255); do
        bytes=$(dd if="$1" bs=1M count=1 skip=$((i * step)) status=none | tr -d '\0' | wc -c) || stop "The data disk $1 cannot be read."
        [ "$bytes" -eq 0 ] || return 1
    done
}

mount_data() {
    local disk="${DATA_DEVICE:-}" path part entry source
    udevadm settle || true
    # Sizes such as Standard_D2als_v6 have NVMe disks, and Ubuntu 22.04 names those by LUN only with this package (24.04 has the same package).
    if [ -z "$disk" ] && [ -e /dev/nvme0 ] && [ ! -b /dev/disk/azure/scsi1/lun0 ] && [ ! -b /dev/disk/azure/data/by-lun/0 ]; then
        apt-get -qq update
        DEBIAN_FRONTEND=noninteractive apt-get -qq -o DPkg::Lock::Timeout=600 install azure-vm-utils >/dev/null
        udevadm trigger --subsystem-match=block --settle
    fi
    for path in /dev/disk/azure/scsi1/lun0 /dev/disk/azure/data/by-lun/0; do
        if [ -z "$disk" ] && [ -b "$path" ]; then disk=$(readlink -f "$path"); fi
    done
    [ -n "$disk" ] || stop 'The data disk of Lab 3.2 (LUN 0) was not found.'

    if mountpoint -q /data; then
        part=$(findmnt -no SOURCE /data)
        lsblk -nrpo NAME "$disk" | grep -qxF "$part" || stop '/data is mounted from another disk.'
    else
        part=$(lsblk -nrpo NAME,FSTYPE "$disk" | awk '$2 == "ext4" { print $1 }')
    fi
    if [ -z "$part" ]; then
        is_empty "$disk" || stop "The data disk $disk is not empty and has no ext4 file system. Nothing was changed on it."
        mkfs.ext4 -q "$disk"
        part=$disk
    fi
    [ "$(wc -l <<<"$part")" -eq 1 ] || stop "The data disk $disk has more than one ext4 file system."
    mkdir -p /data
    # Also when /data is mounted already: a mount made by hand is gone after a restart.
    entry=$(awk '$1 !~ /^#/ && $2 == "/data" { print $1 }' /etc/fstab)
    if [[ $entry == *=* ]]; then source=$(findfs "$entry" 2>/dev/null || true); else source=$(readlink -f "$entry" || true); fi
    if [ -z "$entry" ]; then
        echo "UUID=$(blkid -s UUID -o value "$part") /data ext4 defaults,nofail 0 2" >>/etc/fstab
    elif [ "$source" != "$part" ]; then
        stop 'The /data entry in /etc/fstab names another disk. Correct or delete that line.'
    fi
    mountpoint -q /data || mount /data
}

mount_data

# Without the disk Docker must not start: it would build a new, empty database on the OS disk.
mkdir -p /etc/systemd/system/docker.service.d
printf '[Unit]\nRequiresMountsFor=/data\n' >/etc/systemd/system/docker.service.d/data-disk.conf
systemctl daemon-reload

if ! docker compose version >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get -qq update
    apt-get -qq -o DPkg::Lock::Timeout=600 install docker.io docker-compose-v2 >/dev/null
fi
systemctl enable --now -q docker

# --- Files. The root password of the database is made here once and stays on this VM. ---
umask 077
mkdir -p /data/azerothcore
cd /data/azerothcore
[ -s root-password ] || openssl rand -hex 16 >root-password
printf 'ROOT_PASSWORD=%s\nWORLD_IP=%s\n' "$(cat root-password)" "$WORLD_IP" >.env
base64 -d <<<"$COMPOSE_B64" >compose.yml
docker compose --profile jobs pull -q

# --- Database and map data ---
if [ ! -e import-done ] && [ -d db ]; then
    echo 'The first import never finished: it starts again with an empty database; the old files stay in db-incomplete-*.'
    docker compose down
    mv db "db-incomplete-$(date +%s)"
fi
install -d -m 755 db
install -d -m 755 -o 1000 -g 1000 data
docker compose stop world
docker compose run --rm -T import >import.log 2>&1 || { tail -n 20 import.log >&2; stop 'The database import failed.'; }
touch import-done
docker compose run --rm -T data >data.log 2>&1 || { tail -n 20 data.log >&2; stop 'The map data download failed.'; }

# The old password stays valid until the auth VM has the new one.
docker compose exec -T db sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot' <<SQL
CREATE USER IF NOT EXISTS 'acore_login'@'$AUTH_IP' IDENTIFIED BY '$LOGIN_PASSWORD';
ALTER USER 'acore_login'@'$AUTH_IP' IDENTIFIED BY '$LOGIN_PASSWORD' RETAIN CURRENT PASSWORD;
GRANT SELECT, INSERT, UPDATE, DELETE ON acore_auth.* TO 'acore_login'@'$AUTH_IP';
UPDATE acore_auth.realmlist SET name = 'SkyCraft', address = '$PUBLIC_IP' WHERE id = 1;
SQL

# --- World server: it greets a client as soon as it is ready. ---
docker compose up -d world
for _ in $(seq 1 120); do
    greeting=$(timeout 5 bash -c "exec 3<>/dev/tcp/$WORLD_IP/8085; head -c 4 <&3 | od -An -tx1" 2>/dev/null || true)
    if [[ $greeting == *'ec 01' ]]; then echo 'The world server is ready.'; exit 0; fi
    sleep 10
done
docker compose logs --tail 20 world >&2
stop 'The world server was not ready after 20 minutes.'
