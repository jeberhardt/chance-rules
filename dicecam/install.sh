#!/usr/bin/env bash
# Installs the dice camera on a Raspberry Pi 5 (Raspberry Pi OS Bookworm or later).
#   ./install.sh            packages + a service that starts server.py at boot
#   ./install.sh --no-service   packages only (run python3 server.py by hand)
#   ./install.sh --ngrok <domain> [port]   only set up the ngrok tunnel service,
#       which serves the dicecam port (default: the --port in the installed
#       dicecam service, else 8000) at https://<domain> (your static domain from
#       dashboard.ngrok.com/domains) and starts at boot
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"

if [ "${1:-}" = "--ngrok" ]; then
  DOMAIN="${2:?give your ngrok static domain, e.g. ./install.sh --ngrok my-name.ngrok-free.app}"
  DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN%/}"
  PORT="${3:-$(grep -o -- '--port [0-9]*' /etc/systemd/system/dicecam.service 2>/dev/null | grep -o '[0-9]*$' || true)}"
  PORT="${PORT:-8000}"
  command -v ngrok >/dev/null || { echo "ngrok isn't installed." >&2; exit 1; }
  ngrok config check >/dev/null || { echo "Run: ngrok config add-authtoken <token>" >&2; exit 1; }
  sed -e "s|@DOMAIN@|$DOMAIN|g" -e "s|@PORT@|$PORT|g" -e "s|@USER@|$USER|g" -e "s|/usr/local/bin/ngrok|$(command -v ngrok)|" \
    dicecam-ngrok.service | sudo tee /etc/systemd/system/dicecam-ngrok.service >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl enable dicecam-ngrok.service
  sudo systemctl restart dicecam-ngrok.service
  echo
  echo "Done. Port $PORT is at https://$DOMAIN and the tunnel starts at boot."
  echo "  Logs:     journalctl -u dicecam-ngrok -f"
  echo "  Stop it:  sudo systemctl disable --now dicecam-ngrok"
  exit 0
fi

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
