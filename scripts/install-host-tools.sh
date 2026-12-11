#!/usr/bin/env bash
# Install the official Docker Engine, Compose, and cloudflared packages on Ubuntu.
#
# Example (on Ubuntu)
#   sudo ./install-host-tools.sh
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

if (( EUID != 0 )); then
  echo "Run with sudo: $0" >&2
  exit 1
fi

# The Docker repository uses the Ubuntu release and host architecture.
source /etc/os-release
if [[ "$ID" != ubuntu ]]; then
  echo "This installer requires Ubuntu." >&2
  exit 1
fi
codename=${UBUNTU_CODENAME:-$VERSION_CODENAME}
architecture=$(dpkg --print-architecture)

apt-get update
apt-get install -y ca-certificates curl

# Stage both downloads before installing the signing keys.
key_dir=$(mktemp -d)
trap 'rm -r -- "$key_dir"' EXIT
curl -fsSL --retry 3 https://download.docker.com/linux/ubuntu/gpg -o "$key_dir/docker.asc"
curl -fsSL --retry 3 https://pkg.cloudflare.com/cloudflare-main.gpg -o "$key_dir/cloudflare-main.gpg"
install -d -m 0755 /etc/apt/keyrings
install -m 0644 "$key_dir/docker.asc" /etc/apt/keyrings/docker.asc
install -m 0644 "$key_dir/cloudflare-main.gpg" /etc/apt/keyrings/cloudflare-main.gpg

cat > /etc/apt/sources.list.d/docker.sources <<APT
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $codename
Components: stable
Architectures: $architecture
Signed-By: /etc/apt/keyrings/docker.asc
APT

# Cloudflare publishes a stable repository for Debian-based releases.
cat > /etc/apt/sources.list.d/cloudflared.list <<'APT'
deb [signed-by=/etc/apt/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main
APT

apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin cloudflared
systemctl enable --now docker.service

docker version --format 'Docker Engine {{.Server.Version}}'
docker compose version
cloudflared --version
