#!/bin/sh
# ZeuZ cleanup scheduler. Run one command at a time.
# Run from the directory containing this file and zeuz-cleanup.py.

## First installation needs only this command. It enables and starts the timer.
## Checks every 30 minutes. SIGTERM only after at least 12 observed idle hours.
# sudo sh check-zeuz-cleanup.sh install
#
# Enable or disable scheduled cleanup without uninstalling
# sudo sh check-zeuz-cleanup.sh scheduler add
# sudo sh check-zeuz-cleanup.sh scheduler remove

## Control the timer
# sudo sh check-zeuz-cleanup.sh start
# sudo sh check-zeuz-cleanup.sh stop
# sudo sh check-zeuz-cleanup.sh restart

## Diagnostics
# sudo sh check-zeuz-cleanup.sh check
# sudo sh check-zeuz-cleanup.sh status
# sudo sh check-zeuz-cleanup.sh schedule
# sudo sh check-zeuz-cleanup.sh logs
# sudo sh check-zeuz-cleanup.sh audit

## Completely uninstall
# sudo sh check-zeuz-cleanup.sh remove

## Direct commands for the same operations
# sudo python3 -I zeuz-cleanup.py install
# sudo python3 -I zeuz-cleanup.py audit
# sudo systemctl enable --now zeuz-orphan-cleanup.timer
# sudo systemctl disable --now zeuz-orphan-cleanup.timer
# sudo systemctl start zeuz-orphan-cleanup.timer
# sudo systemctl stop zeuz-orphan-cleanup.timer
# sudo systemctl restart zeuz-orphan-cleanup.timer
# sudo systemctl status zeuz-orphan-cleanup.timer
# sudo systemctl list-timers --all zeuz-orphan-cleanup.timer
# sudo journalctl -u zeuz-orphan-cleanup.service -n 100 --no-pager
# sudo python3 -I zeuz-cleanup.py remove


set -eu

timer=zeuz-orphan-cleanup.timer
service=zeuz-orphan-cleanup.service

usage() {
    cat <<EOF
Usage: sudo sh $0 [command]
  install            Register and start the 30-minute timer for three months
  check              Read-only audit, timer status, next run and logs (default)
  audit              Inspect processes without sending signals
  status             Show timer status and the last service result
  schedule           List previous and next timer runs
  logs               Show the last 100 cleanup log entries
  start|stop|restart Control the timer without changing its boot setting
  scheduler add      Enable at boot and start the installed timer (alias: enable)
  scheduler remove   Disable at boot and stop the timer, keeping files (alias: disable)
  remove             Stop and uninstall the scheduler and delete its observation state
Cleanup requires 12 hours of observed inactivity. No forced kills.
Timer controls do not reset the three-month expiry or interrupt an ongoing scan.
EOF
}

action=${1-check}
if [ "$action" = scheduler ] && [ "$#" -eq 2 ]; then
    case "$2" in
        add) action=enable ;;
        remove) action=disable ;;
        *) usage >&2; exit 2 ;;
    esac
elif [ "$#" -gt 1 ]; then
    usage >&2
    exit 2
fi
case "$action" in
    -h|--help|help) usage; exit 0 ;;
    install|remove|audit|check|status|schedule|logs|start|stop|restart|enable|disable) ;;
    *) usage >&2; exit 2 ;;
esac
if [ "$(uname -s)" != Linux ] || [ "$(id -u)" != 0 ]; then
    echo "Run on the Linux VM with sudo sh $0 $action" >&2
    exit 1
fi

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
collector="$script_dir/zeuz-cleanup.py"
# The Python installer writes both unit files, runs systemctl daemon-reload
# and enables the timer. Its remove command verifies ownership before deleting files.
case "$action" in
    install|remove|audit) exec python3 -I -B -S "$collector" "$action" ;;
    start|stop|restart) exec systemctl "$action" "$timer" ;;
    enable|disable) exec systemctl "$action" --now "$timer" ;;
esac

# Continue showing diagnostics even if an earlier check fails.
result=0
show_check() {
    printf '\n--- %s ---\n' "$1"
    shift
    "$@" || result=1
}
if [ "$action" = check ]; then
    show_check "Process audit (no signals sent)" python3 -I -B -S "$collector" audit
fi
if [ "$action" = check ] || [ "$action" = status ]; then
    show_check "Timer status" systemctl --no-pager --full status "$timer"
    show_check "Last cleanup result" systemctl --no-pager show "$service" \
        -p LoadState -p Result -p ExecMainStatus -p ExecMainExitTimestamp
fi
if [ "$action" = check ] || [ "$action" = schedule ]; then
    show_check "Previous and next scheduled checks" systemctl --no-pager list-timers --all "$timer"
fi
if [ "$action" = check ] || [ "$action" = logs ]; then
    show_check "Last 100 cleanup log entries" journalctl --no-pager -u "$service" -n 100
fi
exit "$result"
