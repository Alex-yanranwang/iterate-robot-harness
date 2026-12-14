#!/usr/bin/env bash
# Launch once. Reuse the same work path to resume, within the original round limit.
set -eu
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-python3}"
work="${NIGHT_WORK:-runs/night-01}"
mode="${NIGHT_MODE:-}"
if [ -z "$mode" ]; then
    if [ -n "${HARNESS_CHAT_URL:-}" ] || [ -n "${HARNESS_MODEL:-}" ]; then
        mode=team
    else
        mode=native
    fi
fi
for arg in "$@"; do
    case "$arg" in
        --work|--work=*|--mode|--mode=*) echo 'Set NIGHT_WORK and NIGHT_MODE in the environment instead.' >&2; exit 2 ;;
    esac
done
"$python_bin" scripts/run.py check >/dev/null
mkdir -p "$work"
if [ -e "$work/STOP" ]; then
    echo "STOP is present in $work. No job started." >&2
    exit 1
fi
echo "PID $$, mode $mode, status $work/status.json"
if [ "$mode" = native ]; then
    echo "DSH should now poll: $python_bin scripts/inbox.py --work $work --wait 60"
fi
exec "$python_bin" -u scripts/overnight.py --mode "$mode" --work "$work" "$@" </dev/null
