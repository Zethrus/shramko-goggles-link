#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Opt-in Arch Linux integration test. No host bus, profiles, interfaces or physical devices.
set -euo pipefail
case "${1:-}" in
    watchdog) ;; # The private controller socket is passed on stdin by pytest.
    renew|expire|session|crash|crash-renewed|profile) exec </dev/null ;;
    *) echo "Usage: bash $0 renew|expire|session|crash|crash-renewed|profile" >&2; exit 2 ;;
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
        --ro-bind "$PWD/tests/n3_loopback.py" /src/n3_loopback.py \
        --ro-bind "$PWD/tests/n3_receiver_pipeline.c" /src/n3_receiver_pipeline.c \
        --ro-bind "$PWD/tests/n3_receiver_stream.h" /src/n3_receiver_stream.h \
        --ro-bind "$PWD/tests/n3_receiver_completion.h" /src/n3_receiver_completion.h \
        --ro-bind "$PWD/goggles-mods/dist-n3-video0/src" /src/receiver \
        --ro-bind "$PWD/tests/n3_network_namespace.py" /src/check.py --chdir /src \
        /usr/bin/bash -eu -c "$2" lab "$1"
' lab "$1" "$(cat <<'LAB'
[[ $(ls /sys/class/net) == lo && ! -e /run/dbus/system_bus_socket ]]
if [[ $1 == session ]]; then
    cc -std=gnu11 -O2 -Wall -I/src/receiver -DN3_TEST_STREAM n3_receiver_pipeline.c \
        -pthread -ldl $(pkg-config --cflags --libs libavcodec libavutil libswscale) -o /tmp/receiver
fi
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
        if [[ $1 == profile ]]; then
            # Leave DHCP waiting for a lease on the isolated link throughout the test.
            nmcli connection add type ethernet ifname n3lab0 con-name n3-auto \
                connection.autoconnect yes ipv4.method auto ipv4.dhcp-timeout 240 ipv6.method disabled
            nmcli -w 0 connection up n3-auto
        fi
        /usr/bin/python -IBu /src/check.py "$1"
        exit
    fi
    sleep .1
done
echo 'Isolated NetworkManager did not expose a disconnected test adapter.' >&2
exit 1
LAB
)"
