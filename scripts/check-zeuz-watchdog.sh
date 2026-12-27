#!/bin/sh
# Linux: list nonempty watchdog files with a matching trigger, in UTC.
# Pass a directory to limit the search. Run with sudo for all node users.
export TZ=UTC
find "${1:-/}" -type f -path '*/AutomationLog/watchdog/*' \( -name 'stall_*_pid*.txt' -o -name 'interpreter_frozen.txt' \) -size +0c -exec grep -qE 'ZeuZ Node watchdog|^Timeout \(' {} \; -printf '%TY-%Tm-%Td %TH:%TM:%TS UTC %s bytes %p\n' -exec grep -m1 -E 'ZeuZ Node watchdog|^Timeout \(' {} \;
