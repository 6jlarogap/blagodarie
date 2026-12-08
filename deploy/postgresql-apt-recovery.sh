#!/bin/sh
set -eu

# APT serializes its dpkg hooks and can run each phase in a different process.
snapshot=/run/blagodarie-postgresql-apt
database=postgresql@18-doverabot.service

case "$1" in
    clear)
        rm -f "$snapshot"
        ;;
    before)
        upgrading=false
        while IFS= read -r package; do
            case "$package" in
                */postgresql-18_*.deb) upgrading=true ;;
            esac
        done
        "$upgrading" || exit 0
        systemctl is-active --quiet "$database" || exit 0

        umask 077
        {
            printf '%s\n' "$database"
            for service in blagodarie-gunicorn.service telegram-bot.service; do
                if systemctl is-active --quiet "$service"; then
                    printf '%s\n' "$service"
                fi
            done
        } > "$snapshot"
        ;;
    after)
        [ -f "$snapshot" ] || exit 0
        set --
        while IFS= read -r service; do
            if ! systemctl is-active --quiet "$service"; then
                set -- "$@" "$service"
            fi
        done < "$snapshot"
        rm -f "$snapshot"
        [ "$#" -gt 0 ] || exit 0

        # An interrupted upgrade can leave the cluster binaries unconfigured.
        [ "$(dpkg-query -W -f='${db:Status-Status}' postgresql-18)" = installed ] || exit 0
        systemctl start "$@"
        ;;
    *)
        exit 2
        ;;
esac
