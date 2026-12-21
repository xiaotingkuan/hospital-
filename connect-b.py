"""Discover the authorized computer B and activate its two shards when ready."""

import ipaddress
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CREDS = ROOT / "b-credentials.json"
REMOTE = ROOT / "remote-b.json"
COMPOSE = ["docker", "compose", "--env-file", ".env.server", "-f", "compose.server.yaml"]
CHECK = """
import json, sys, pymysql
config = json.load(sys.stdin)
for campus, port, database in [(2, 23362, "hospital_east"), (4, 23364, "hospital_campus4")]:
    with pymysql.connect(host=config["host"], port=port, user="hospital",
                         password=config[f"campus{campus}_password"],
                         database=database, connect_timeout=4, read_timeout=4) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT DISTINCT campus_id FROM department")
            assert cursor.fetchall() == ((campus,),)
"""


def run(args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def discover():
    status = json.loads(run(["tailscale", "status", "--json"], capture_output=True).stdout)
    peers = [
        peer for peer in status.get("Peer", {}).values()
        if peer.get("HostName") == "hospital-b" and "tag:hospital-b" in peer.get("Tags", [])
        and peer.get("Online")
    ]
    if len(peers) != 1:
        return None
    return next((str(ipaddress.IPv4Address(ip)) for ip in peers[0].get("TailscaleIPs", [])
                 if ":" not in ip and ipaddress.IPv4Address(ip) in ipaddress.IPv4Network("100.64.0.0/10")), None)


def write_remote(data):
    temporary = REMOTE.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(data, file)
    temporary.replace(REMOTE)


def main():
    credentials = json.loads(CREDS.read_text())
    host = discover()
    if not host:
        print("Waiting for hospital-b in the private network.")
        return
    target = {"host": host, **credentials}
    previous = json.loads(REMOTE.read_text()) if REMOTE.exists() else None
    if previous == target:
        return
    try:
        run(COMPOSE + ["exec", "-T", "api", "python", "-c", CHECK],
            input=json.dumps(target), text=True, capture_output=True, timeout=30)
    except (subprocess.SubprocessError, OSError):
        print("Hospital B found; waiting for both MySQL databases.")
        return
    write_remote(target)
    try:
        run(["bash", "deploy-server.sh"], timeout=600)
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:28000/campuses", timeout=10) as response:
            campuses = json.load(response)["items"]
        if {item["campus_id"] for item in campuses} != {1, 2, 3, 4}:
            raise RuntimeError("Four-campus verification failed.")
        print("Four campuses connected and healthy.")
    except Exception:
        if previous is None:
            REMOTE.unlink(missing_ok=True)
        else:
            write_remote(previous)
        run(["bash", "deploy-server.sh"], timeout=600)
        raise


if __name__ == "__main__":
    main()
