#!/bin/zsh
# read.sh <backend folder of a clone> <copy's data folder> <list of files> [how many]: see read.py
export LIVE_ROOT="${LIVE_ROOT:-$HOME/project/Abubakar}"
HERE="${0:A:h}"
cd "$1" || exit 1
shift
PYTHONPATH="$PWD" exec nice -n 19 sandbox-exec -D LIVE="$LIVE_ROOT" -f "$HERE/fence.sb" "$LIVE_ROOT/.venv/bin/python" -B "$HERE/read.py" "$@"
