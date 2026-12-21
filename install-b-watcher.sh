#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
test -f b-credentials.json
chmod 600 b-credentials.json
docker compose -f compose.tunnel.yaml exec -T b-tunnel /usr/sbin/sshd -t -f /etc/ssh/hospital_sshd_config
project_dir="$(pwd -P)"
cat >/etc/systemd/system/hospital-connect-b.service <<EOF
[Unit]
Description=Connect hospital B database shards
After=docker.service

[Service]
Type=oneshot
WorkingDirectory=$project_dir
ExecStart=/usr/bin/python3 "$project_dir/connect-b.py"
TimeoutStartSec=1200
EOF
cat >/etc/systemd/system/hospital-connect-b.timer <<'EOF'
[Unit]
Description=Discover hospital B database shards

[Timer]
OnBootSec=20s
OnUnitInactiveSec=30s
AccuracySec=1s
Unit=hospital-connect-b.service

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now hospital-connect-b.timer
systemctl start hospital-connect-b.service
systemctl is-active hospital-connect-b.timer
journalctl -u hospital-connect-b.service -n 8 --no-pager
