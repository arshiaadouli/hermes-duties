#!/usr/bin/env bash
#
# Build the web version of the app and serve it.
#
# From any folder:   mobile/run-web.sh [port]
#
# 1. Exports the app for the browser into mobile/dist (npx expo export --platform web).
# 2. Serves mobile/dist at http://localhost:<port> (default 8081). Ctrl+C stops it.
#
# The page finds the backend at the same host, port 8002 (see src/config.js),
# so start it too: server/run.sh
#
# Set SKIP_BUILD=1 to serve the existing dist without rebuilding.

port="${1:-8081}"

if ! [[ "$port" =~ ^[0-9]+$ ]] || (( port < 1 || port > 65535 )); then
    echo "Usage: $0 [port]   (default 8081)" >&2
    exit 2
fi

mobile_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$mobile_dir" || exit 1

# Use nvm's Node when it is installed (a script doesn't load it by itself).
export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
if [[ -s "$NVM_DIR/nvm.sh" ]]; then
    # shellcheck disable=SC1091
    source "$NVM_DIR/nvm.sh" >/dev/null
    nvm use --silent default >/dev/null 2>&1 || nvm use --silent --lts >/dev/null 2>&1
fi

for tool in node npx python3; do
    command -v "$tool" >/dev/null || { echo "Missing: $tool" >&2; exit 1; }
done

node_major="$(node -p 'process.versions.node.split(".")[0]')"
if [[ -z "$SKIP_BUILD" ]] && (( node_major < 20 )); then
    echo "Node $(node -v) is too old to build the app; it needs Node 20 or newer." >&2
    echo "Install it with nvm:  nvm install --lts && nvm alias default lts/*" >&2
    exit 1
fi

[[ -d node_modules ]] || npm install || exit 1

if [[ -z "$SKIP_BUILD" ]]; then
    echo "Building the web app into $mobile_dir/dist"
    npx expo export --platform web --clear || { echo "Build failed." >&2; exit 1; }
fi

if ss -Hltn "sport = :$port" 2>/dev/null | grep -q .; then
    echo "Port $port is already in use. Pick another: $0 <port>" >&2
    exit 1
fi

echo "Serving http://localhost:$port  (Ctrl+C to stop)"
exec python3 -m http.server "$port" --directory "$mobile_dir/dist"
