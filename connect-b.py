"""Discover the authorized computer B and activate its two shards when ready."""

import json
import os
import subprocess
import time
import urllib.request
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


def healthy_campuses():
    with urllib.request.urlopen("http://127.0.0.1:28000/health", timeout=5) as response:
        if json.load(response)["status"] != "ok":
            return set()
    with urllib.request.urlopen("http://127.0.0.1:28000/campuses", timeout=5) as response:
        return {item["campus_id"] for item in json.load(response)["items"]}


def activate(expected):
    run(["python3", "server-config.py"], timeout=30)
    run(COMPOSE + ["restart", "proxy"], timeout=60)
    run(COMPOSE + ["up", "-d", "--no-build", "--no-deps", "api"], timeout=60)
    for _ in range(45):
        try:
            if healthy_campuses() == expected:
                return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(2)
    raise RuntimeError("Campus verification failed after restart.")


def write_remote(data):
    temporary = REMOTE.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(data, file)
    temporary.replace(REMOTE)


def main():
    credentials = json.loads(CREDS.read_text())
    target = {"host": "b-tunnel", **credentials}
    previous = json.loads(REMOTE.read_text()) if REMOTE.exists() else None
    try:
        run(COMPOSE + ["exec", "-T", "api", "python", "-c", CHECK],
            input=json.dumps(target), text=True, capture_output=True, timeout=30)
    except (subprocess.SubprocessError, OSError):
        print("Waiting for computer B and both MySQL databases via SSH.")
        return
    if previous == target:
        try:
            if healthy_campuses() == {1, 2, 3, 4}:
                print("Four campuses connected and healthy.")
                return
        except (OSError, ValueError, KeyError):
            pass
    write_remote(target)
    try:
        activate({1, 2, 3, 4})
        print("Four campuses connected and healthy.")
    except Exception:
        rollback = previous if previous != target else None
        if rollback is None:
            REMOTE.unlink(missing_ok=True)
        else:
            write_remote(rollback)
        activate({1, 3} if rollback is None else {1, 2, 3, 4})
        raise


if __name__ == "__main__":
    main()
