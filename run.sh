#!/bin/bash
# Start Seth's Parts on the Pi, reachable from other machines on the network.
#
# The only difference from the Mac's run.sh is the bind address: 0.0.0.0 instead of
# 127.0.0.1, so the Mac, a phone, or the workshop kiosk can open it. Anything bound to
# 127.0.0.1 is reachable from that machine alone.
cd "$(dirname "$0")" || exit 1
set -a; . ./.env; set +a
exec ./venv/bin/gunicorn config.wsgi:application --bind 0.0.0.0:3200 --workers 2
