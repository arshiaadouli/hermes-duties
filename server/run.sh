#!/usr/bin/env bash
#
# Restart the backend: stop whatever is listening on port 8002, then start the server there.
#
# From any folder:   server/run.sh [port]
#
# 1. Stops every process listening on the port, along with its child processes.
# 2. Waits until the port is free.
# 3. Runs `python -m app` with the server's .venv, in this terminal. Ctrl+C stops it.
#
# The port is passed to the server as PORT, which overrides PORT in .env.
# Linux counterpart of run.ps1.

port="${1:-8002}"

if ! [[ "$port" =~ ^[0-9]+$ ]] || (( port < 1 || port > 65535 )); then
    echo "Usage: $0 [port]   (default 8002)" >&2
    exit 2
fi

server_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python="$server_dir/.venv/bin/python"

red()  { printf '\033[31m%s\033[0m\n' "$*" >&2; }

if [[ ! -x "$python" ]]; then
    red "No virtual environment at $python"
    echo 'Set it up first: README.md, section 1.' >&2
    exit 1
fi

if ! command -v ss >/dev/null; then
    red "This script needs 'ss' (package iproute2)."
    exit 1
fi

# Lines of `ss` for sockets listening on the port. Empty when the port is free.
port_sockets() {
    ss -Hltnp "sport = :$port" 2>/dev/null
}

# PIDs listening on the port. `ss` only shows the PIDs of other users' processes to root.
port_listeners() {
    port_sockets | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -un
}

# Prints a PID and all of its descendants.
process_tree() {
    local child
    echo "$1"
    for child in $(pgrep -P "$1"); do
        process_tree "$child"
    done
}

# 1. Stop what holds the port, child processes included (e.g. uvicorn --reload workers).
for pid in $(port_listeners); do
    (( pid <= 1 )) && continue   # never init
    name="$(ps -o comm= -p "$pid" 2>/dev/null)"
    echo "Stopping ${name:-unknown process} (PID $pid) on port $port"
    kill -KILL $(process_tree "$pid") 2>/dev/null
done

# 2. Wait for the port to be released.
deadline=$(( SECONDS + 10 ))
while [[ -n "$(port_sockets)" ]]; do
    if (( SECONDS >= deadline )); then
        holders="$(port_listeners | paste -sd, | sed 's/,/, /g')"
        if [[ -n "$holders" ]]; then
            red "Port $port is still in use by PID $holders. Stop it yourself, then run this again."
        else
            red "Port $port is still in use by another user's process. Stop it yourself (try: sudo ss -ltnp 'sport = :$port'), then run this again."
        fi
        exit 1
    fi
    sleep 0.25
done

# 3. Start a new instance in this terminal.
echo "Starting the backend on port $port"
cd "$server_dir" || exit 1
PORT="$port" exec "$python" -m app
