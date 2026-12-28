#!/bin/bash
# Runs as root on the world VM through a managed Run Command (../bicep/main.bicep), and may run again.
# Input: COMPOSE_B64, LOGIN_PASSWORD, AUTH_IP, WORLD_IP, PUBLIC_IP. Never add 'set -x': it prints the password.
set -euo pipefail

stop() { echo "[ERROR] $1" >&2; exit 1; }

# --- Data disk of Lab 3.2 (LUN 0) at /data. Only a disk that is all empty is formatted. ---
mount_data() {
    local disk="${DATA_DEVICE:-}" path part
    for path in /dev/disk/azure/scsi1/lun0 /dev/disk/azure/data/by-lun/0; do
        if [ -z "$disk" ] && [ -b "$path" ]; then disk=$(readlink -f "$path"); fi
    done
    [ -n "$disk" ] || stop 'The data disk of Lab 3.2 (LUN 0) was not found.'

    if mountpoint -q /data; then
        lsblk -nrpo NAME "$disk" | grep -qxF "$(findmnt -no SOURCE /data)" || stop '/data is mounted from another disk.'
        return
    fi
    part=$(lsblk -nrpo NAME,FSTYPE "$disk" | awk '$2 == "ext4" { print $1 }')
    if [ -z "$part" ]; then
        if [ "$(lsblk -nro NAME "$disk" | wc -l)" -ne 1 ] || [ -n "$(wipefs -n "$disk")" ] ||
            [ "$(head -c 1M "$disk" | tr -d '\0' | wc -c)" -ne 0 ]; then
            stop "The data disk $disk is not empty and has no ext4 file system. Nothing was changed on it."
        fi
        mkfs.ext4 -q "$disk"
        part=$disk
    fi
    [ "$(wc -l <<<"$part")" -eq 1 ] || stop "The data disk $disk has more than one ext4 file system."
    mkdir -p /data
    grep -qE '^[^#]\S*\s+/data\s' /etc/fstab || echo "UUID=$(blkid -s UUID -o value "$part") /data ext4 defaults,nofail 0 2" >>/etc/fstab
    mount /data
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
