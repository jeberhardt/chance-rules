#!/usr/bin/env bash
# Installs the dice camera on a Raspberry Pi 5 (Raspberry Pi OS Bookworm or later).
#   ./install.sh            packages + a service that starts server.py at boot
#   ./install.sh --no-service   packages only (run python3 server.py by hand)
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"

echo "Installing OpenCV, scikit-learn, NumPy and picamera2…"
sudo apt-get update
sudo apt-get install -y python3-opencv python3-sklearn python3-numpy python3-picamera2

mkdir -p data static
if [ ! -f static/p5.min.js ]; then
  echo "static/p5.min.js is missing: the grid page needs it." >&2
fi

if [ "${1:-}" = "--no-service" ]; then
  echo "Done. Start it with:  python3 server.py"
  exit 0
fi

echo "Setting up the dicecam service…"
sed -e "s|@DIR@|$DIR|g" -e "s|@USER@|$USER|g" dicecam.service | sudo tee /etc/systemd/system/dicecam.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now dicecam.service

echo
echo "Done. The dice camera is running and starts at boot."
echo "  Setup page:  http://localhost:8000/setup   (or http://$(hostname).local:8000/setup)"
echo "  Logs:        journalctl -u dicecam -f"
echo "  Stop it:     sudo systemctl stop dicecam"
echo
echo "If you use dicectl to run your servers instead, turn this service off so they"
echo "don't both use port 8000:  sudo systemctl disable --now dicecam"
