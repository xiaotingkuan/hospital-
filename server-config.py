"""Render the server Compose environment and Proxy configuration."""

import ipaddress
import json
import re
import secrets
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env.server"
SECRET_KEYS = ("MYSQL_ROOT_PASSWORD", "MYSQL_APP_PASSWORD", "PROXY_PASSWORD", "APP_SECRET", "DEMO_PASSWORD")


def private_address(value):
    if value == "b-tunnel":
        return value
    address = ipaddress.IPv4Address(value)
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
    if not any(address in ipaddress.IPv4Network(network) for network in networks):
        raise ValueError("Computer B must use a LAN or VPN address.")
    return address


def main():
    settings = {}
    if ENV.exists():
        settings = dict(line.split("=", 1) for line in ENV.read_text().splitlines())
    for key in SECRET_KEYS:
        if ENV.exists() and not re.fullmatch(r"[a-f0-9]{48}", settings.get(key, "")):
            raise ValueError(f"Missing or invalid setting {key}; preserve the original database credentials.")
        settings.setdefault(key, secrets.token_hex(24))
    sources = {
        0: ("mysql-central:3306/hospital_central", settings["MYSQL_APP_PASSWORD"]),
        2: ("mysql-north:3306/hospital_campus3", settings["MYSQL_APP_PASSWORD"]),
    }
    remote_file = ROOT / "remote-b.json"
    if remote_file.is_file():
        remote = json.loads(remote_file.read_text())
        host = private_address(remote["host"])
        for source, campus, default_port, db in (
            (1, 2, 23362, "hospital_east"), (3, 4, 23364, "hospital_campus4"),
        ):
            port = remote.get(f"campus{campus}_port", default_port)
            password = remote[f"campus{campus}_password"]
            if type(port) is not int or not 1 <= port <= 65535 or not isinstance(password, str) or not password:
                raise ValueError(f"Invalid Computer B credentials or port for campus {campus}.")
            sources[source] = (f"{host}:{port}/{db}", password)

    source_ids = sorted(sources)
    settings["ENABLED_CAMPUS_IDS"] = ",".join(str(source + 1) for source in source_ids)
    proxy = ROOT / "proxy"
    folder = proxy / "server-conf"
    folder.mkdir(exist_ok=True)
    global_yaml = (proxy / "global.yaml.in").read_text()
    (folder / "global.yaml").write_text(global_yaml.replace("@PROXY_PASSWORD@", settings["PROXY_PASSWORD"]))
    rules = (proxy / "database-hospital.yaml.in").read_text().split("\nrules:", 1)[1]
    rules = re.sub(
        r"ds_\$\{0\.\.3\}\.(\w+)",
        lambda match: ",".join(f"ds_{source}.{match[1]}" for source in source_ids),
        rules,
    )
    database_yaml = "databaseName: hospital\ndataSources:\n"
    for source in source_ids:
        location, password = sources[source]
        url = f"jdbc:mysql://{location}?useSSL=false&allowPublicKeyRetrieval=true"
        database_yaml += (
            f"  ds_{source}:\n    url: {json.dumps(url)}\n"
            f"    username: hospital\n    password: {json.dumps(password)}\n"
        )
    (folder / "database-hospital.yaml").write_text(database_yaml + "rules:" + rules)
    ENV.touch(mode=0o600, exist_ok=True)
    ENV.chmod(0o600)
    ENV.write_text("".join(f"{key}={settings[key]}\n" for key in (*SECRET_KEYS, "ENABLED_CAMPUS_IDS")))
    print(f"Configured campuses: {settings['ENABLED_CAMPUS_IDS']}")


if __name__ == "__main__":
    main()
