#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
curl -fsS http://127.0.0.1:28000/health
docker network inspect hospital-v2-server_default >/dev/null
umask 077
mkdir -p tunnel-state
if [ ! -f tunnel-state/ssh_host_ed25519_key ]; then
    ssh-keygen -q -t ed25519 -N '' -f tunnel-state/ssh_host_ed25519_key
fi
if [ ! -f tunnel-state/b_client_key ]; then
    ssh-keygen -q -t ed25519 -N '' -f tunnel-state/b_client_key
fi
cp tunnel-state/b_client_key.pub tunnel-state/authorized_keys
chmod 644 tunnel-state/authorized_keys
python3 - <<'PY'
import json
import secrets
from pathlib import Path

credentials = Path("b-credentials.json")
if not credentials.exists():
    credentials.write_text(json.dumps({f"campus{i}_password": secrets.token_hex(24) for i in (2, 4)}))
data = json.loads(credentials.read_text())
for key in ("campus2_password", "campus4_password"):
    if not data.get(key):
        raise ValueError(f"Missing {key}")
credentials.chmod(0o600)
state = Path("tunnel-state")
host = "121.196.247.148"
public_key = " ".join((state / "ssh_host_ed25519_key.pub").read_text().split()[:2])
enrollment = {
    **data,
    "server_host": host,
    "server_port": 2222,
    "private_key": (state / "b_client_key").read_text(),
    "known_hosts": f"[{host}]:2222 {public_key}\n",
}
path = Path("b-enrollment.json")
path.write_text(json.dumps(enrollment, indent=2))
path.chmod(0o600)
PY
docker compose -f compose.tunnel.yaml up -d --build --wait
docker compose -f compose.tunnel.yaml exec -T b-tunnel \
    /usr/sbin/sshd -t -f /etc/ssh/hospital_sshd_config
docker compose -f compose.tunnel.yaml ps
bash install-b-watcher.sh
echo "SSH gateway ready; waiting for computer B."
