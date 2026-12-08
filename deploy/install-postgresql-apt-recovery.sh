#!/bin/bash
set -euo pipefail

if (( EUID != 0 )); then
    echo "Run this installer as root." >&2
    exit 1
fi

deploy_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
install -D -o root -g root -m 0755 "$deploy_dir/postgresql-apt-recovery.sh" /usr/local/libexec/blagodarie-postgresql-apt-recovery
install -D -o root -g root -m 0644 "$deploy_dir/postgresql-apt-recovery.conf" /etc/apt/apt.conf.d/99blagodarie-postgresql-recovery
