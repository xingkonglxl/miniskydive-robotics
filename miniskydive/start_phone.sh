#!/bin/bash
# Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$ROOT/start_app.sh" phone "$@"
