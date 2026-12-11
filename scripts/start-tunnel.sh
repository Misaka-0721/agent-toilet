#!/usr/bin/env bash
# Enable a remotely managed Cloudflare Tunnel using a token stored on the host.
#
# Example (replace the path with your private token file on the VM)
#   sudo ./start-tunnel.sh /path/to/private/tunnel-token
# On subsequent runs, use the saved token file
#   sudo ./start-tunnel.sh
set -euo pipefail

if [[ ${1:-} == --help ]]; then
  echo "Usage: sudo $0 [path-to-tunnel-token-file]"
  exit 0
fi
if (( EUID != 0 || $# > 1 )); then
  echo "Usage: sudo $0 [path-to-tunnel-token-file]" >&2
  exit 1
fi

token_path=/etc/cloudflared/tunnel.token
source_token=${1:-$token_path}
if [[ ! -f "$source_token" || ! -s "$source_token" ]]; then
  echo "Provide the token file for a remotely managed Cloudflare Tunnel." >&2
  exit 1
fi
if [[ ! -x /usr/bin/cloudflared ]]; then
  echo "Install cloudflared first with install-host-tools.sh." >&2
  exit 1
fi

# Keep the token out of shell arguments and unit files. systemd gives the
# connector a read-only credential file at runtime.
install -d -m 0700 /etc/cloudflared
if [[ ! "$source_token" -ef "$token_path" ]]; then
  install -m 0600 -o root -g root "$source_token" "$token_path"
fi
chown root:root "$token_path"
chmod 0600 "$token_path"

cat > /etc/systemd/system/cloudflared-tunnel.service <<'UNIT'
[Unit]
Description=Cloudflare Tunnel connector
Wants=network-online.target
After=network-online.target

[Service]
Type=notify
DynamicUser=yes
LoadCredential=tunnel-token:/etc/cloudflared/tunnel.token
ExecStart=/usr/bin/cloudflared tunnel --no-autoupdate run --token-file %d/tunnel-token
TimeoutStartSec=60s
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable cloudflared-tunnel.service
# Restart so invoking the script with a replacement token applies it.
systemctl restart cloudflared-tunnel.service
systemctl is-active cloudflared-tunnel.service
