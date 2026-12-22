#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Opt-in Arch Linux integration test. No host bus, profiles, interfaces or physical devices.
set -euo pipefail
case "${1:-}" in
    renew|expire) ;;
    *) echo "Usage: bash $0 renew|expire" >&2; exit 2 ;;
esac
cd "$(dirname "$0")/.."
exec unshare --user --map-root-user --net --mount --pid --fork --kill-child --mount-proc \
    --uts --ipc --propagation private /usr/bin/bash -euc '
    # Remount sysfs so NetworkManager sees the new network namespace.
    mount -t sysfs -o ro,nosuid,nodev,noexec sysfs /sys
    exec bwrap --die-with-parent --clearenv --setenv PATH /usr/bin --setenv HOME /root \
        --cap-add CAP_NET_ADMIN --cap-add CAP_NET_RAW \
        --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/bin /sbin \
        --symlink usr/lib /lib --symlink usr/lib /lib64 --ro-bind /sys /sys \
        --dev /dev --proc /proc --tmpfs /tmp --dir /run --dir /etc --dir /var --dir /root \
        --ro-bind "$PWD/linux" /src/linux --ro-bind "$PWD/eyepiece-pc" /src/eyepiece-pc \
        --ro-bind "$PWD/orchestrator" /src/orchestrator \
        --ro-bind "$PWD/tests/n3_network_namespace.py" /src/check.py --chdir /src \
        /usr/bin/bash -eu -s -- "$1"
' lab "$1" <<'LAB'
[[ $(ls /sys/class/net) == lo && ! -e /run/dbus/system_bus_socket ]]
printf 'root:x:0:0:root:/root:/bin/bash\n' >/etc/passwd
printf 'root:x:0:\n' >/etc/group
dbus-uuidgen --ensure=/etc/machine-id
ip link set lo up
ip link add n3lab0 type veth peer name n3peer0
ip link set n3peer0 up
mkdir -p /etc/NetworkManager /var/lib/NetworkManager
cat > /etc/NetworkManager/NetworkManager.conf <<'CONF'
[main]
plugins=keyfile
no-auto-default=*
dns=none
rc-manager=unmanaged
[connectivity]
enabled=false
[keyfile]
unmanaged-devices=interface-name:n3peer0
[device-lab]
match-device=interface-name:n3lab0
managed=1
CONF
export DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/n3-test-bus
dbus-daemon --session --fork --address="$DBUS_SYSTEM_BUS_ADDRESS"
NetworkManager --version
NetworkManager --no-daemon >/tmp/nm.log 2>&1 &
manager=$!
trap 'kill "$manager" 2>/dev/null || true; wait "$manager" || true' EXIT
for i in {1..80}; do
    if nmcli -g GENERAL.STATE device show n3lab0 2>/dev/null | grep -q '^30 '; then
        /usr/bin/python -IBu /src/check.py "$1"
        exit
    fi
    sleep .1
done
echo 'Isolated NetworkManager did not expose a disconnected test adapter.' >&2
exit 1
LAB
