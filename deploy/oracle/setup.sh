#!/usr/bin/env bash
# One-time setup of the ViralClip backend on a fresh Ubuntu VM (Oracle Cloud
# Always Free Arm, or any Ubuntu 22.04/24.04 server). Safe to run again: it
# updates the code and restarts the stack.
#
#   curl -fsSL https://raw.githubusercontent.com/shashan-kh/viralclip-monorepo/main/deploy/oracle/setup.sh -o setup.sh
#   bash setup.sh
set -euo pipefail

REPO_URL="https://github.com/shashan-kh/viralclip-monorepo.git"
APP_DIR="$HOME/viralclip-monorepo"
STACK_DIR="$APP_DIR/deploy/oracle"

say() { printf '\n==> %s\n' "$*"; }

say "Installing Docker, Compose and git"
export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -y
sudo -E apt-get install -y docker.io docker-compose-v2 git iptables-persistent
sudo systemctl enable --now docker

say "Opening ports 80 and 443 in the VM firewall"
# Oracle's Ubuntu images block everything except SSH with iptables rules.
for port in 80 443; do
  sudo iptables -C INPUT -p tcp --dport "$port" -j ACCEPT 2>/dev/null \
    || sudo iptables -I INPUT -p tcp --dport "$port" -j ACCEPT
done
sudo netfilter-persistent save

if ! swapon --show | grep -q .; then
  say "Adding 4 GB of swap (headroom for Whisper and FFmpeg)"
  sudo fallocate -l 4G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

say "Getting the code"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" pull --ff-only
else
  git clone "$REPO_URL" "$APP_DIR"
fi

cd "$STACK_DIR"
if [ ! -f .env ]; then
  say "Creating .env"
  cp .env.example .env
  ip=$(curl -fsS https://api.ipify.org || true)
  if [ -n "$ip" ]; then
    sed -i "s/^DOMAIN=.*/DOMAIN=${ip//./-}.sslip.io/" .env
  fi
  key=""
  if [ -t 0 ]; then
    read -rsp "Paste your Gemini API key (input hidden, Enter to skip): " key; echo
  else
    echo "No terminal: skipping the Gemini key. Add it to $STACK_DIR/.env later."
  fi
  if [ -n "$key" ]; then
    sed -i "s|^GEMINI_API_KEY=.*|GEMINI_API_KEY=${key}|" .env
  fi
  chmod 600 .env
fi
grep -q '^DOMAIN=.\+' .env || { echo "Set DOMAIN in $STACK_DIR/.env, then run this again."; exit 1; }

say "Building and starting (the first build takes several minutes)"
mkdir -p data caddy-data
sudo docker compose up -d --build

domain=$(grep '^DOMAIN=' .env | cut -d= -f2)
say "Done. Backend: https://${domain}   (check: https://${domain}/health)"
echo "Set NEXT_PUBLIC_API_URL=https://${domain} in Vercel and redeploy the website."
