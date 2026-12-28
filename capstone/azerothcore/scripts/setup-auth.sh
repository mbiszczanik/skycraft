#!/bin/bash
# Runs as root on the auth VM through a managed Run Command (../bicep/main.bicep), and may run again.
# Input: COMPOSE_B64, LOGIN_PASSWORD, WORLD_IP. Never add 'set -x': it prints the password.
set -euo pipefail

if ! docker compose version >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get -qq update
    apt-get -qq -o DPkg::Lock::Timeout=600 install docker.io docker-compose-v2 >/dev/null
fi
systemctl enable --now -q docker

umask 077
mkdir -p /opt/azerothcore
cd /opt/azerothcore
printf 'LOGIN_PASSWORD=%s\nWORLD_IP=%s\n' "$LOGIN_PASSWORD" "$WORLD_IP" >.env
base64 -d <<<"$COMPOSE_B64" >compose.yml
docker compose pull -q
docker compose up -d

# An unknown account gets the answer 00 00 04 only after a look into the database.
hello='\x00\x08\x21\x00WoW\x00\x03\x03\x05\x34\x3068x\x00niW\x00SUne\x00\x00\x00\x00\x7f\x00\x00\x01\x03A-B'
for _ in $(seq 1 30); do
    answer=$(timeout 5 bash -c "exec 3<>/dev/tcp/127.0.0.1/3724; printf '$hello' >&3; head -c 3 <&3 | od -An -tx1" 2>/dev/null || true)
    if [ "$answer" = ' 00 00 04' ]; then echo 'The login server is ready.'; exit 0; fi
    sleep 5
done
docker compose logs --tail 20 auth >&2
echo '[ERROR] The login server was not ready after 150 seconds.' >&2
exit 1
