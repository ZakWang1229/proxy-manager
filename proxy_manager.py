"""Manage subscription nodes and loopback proxy ports."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from time import perf_counter, sleep
from urllib.parse import quote

import yaml
if __package__:
    from .convert import build
else:
    from convert import build

ROOT = Path(__file__).resolve().parent
SECRETS = Path.home() / ".secrets/proxy_manager"
SERVICE = "ProxyManagerBox"
INSTALL = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / SERVICE


def api(path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", 19091, timeout=6)
    try:
        token = (SECRETS / "controller.key").read_text("ascii").strip()
        conn.request("PUT" if body else "GET", path, json.dumps(body) if body else None,
                     {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        r = conn.getresponse()
        if r.status not in (200, 204):
            raise RuntimeError(f"HTTP {r.status}")
        return json.loads(r.read() or "{}")
    finally:
        conn.close()


CONFIG = INSTALL / "data/config.json"


LINUX = sys.platform.startswith("linux")
if LINUX:
    os.umask(0o077)
    CONFIG = SECRETS / "config.json"


def service_state():
    if LINUX:
        result = subprocess.run(["systemctl", "is-active", "--quiet", "proxy-manager"])
        return "RUNNING" if result.returncode == 0 else "STOPPED"
    result = subprocess.run(["sc.exe", "query", SERVICE], capture_output=True, check=True)
    for state in (b"RUNNING", b"STOPPED", b"STOP_PENDING", b"START_PENDING"):
        if state in result.stdout:
            return state.decode()
    raise RuntimeError("Unexpected service state")


def control(operation):
    if operation == "restart":
        control("stop")
        control("start")
        return
    if LINUX:
        subprocess.run(["sudo", "systemctl", operation, "proxy-manager"], check=True)
        return
    target = "RUNNING" if operation == "start" else "STOPPED"
    if service_state() != target:
        result = subprocess.run(["sc.exe", operation, SERVICE], capture_output=True)
        if result.returncode:
            raise RuntimeError(f"Service {operation} failed (Windows {result.returncode})")
    for _ in range(60):
        if service_state() == target:
            if target == "STOPPED":
                return
            try:
                api("/version")
                for listener in json.loads(CONFIG.read_bytes())["inbounds"]:
                    with socket.create_connection(("127.0.0.1", listener["listen_port"]), timeout=1):
                        pass
                return
            except (OSError, http.client.HTTPException):
                pass
        sleep(0.25)
    raise RuntimeError(f"Service {operation} timed out")


def write_config(data):
    # Keep the existing file and its restricted ACL. No directory write access needed.
    with CONFIG.open("r+b") as stream:
        stream.write(data)
        stream.truncate()
        stream.flush()
        os.fsync(stream.fileno())


def apply_config(data):
    previous = CONFIG.read_bytes()
    if json.loads(previous) == json.loads(data):
        print("Config unchanged")
        return
    backup = SECRETS / "previous.json"
    backup.write_bytes(previous)
    running = service_state() == "RUNNING"
    try:
        write_config(data)
        if running:
            control("restart")
    except (Exception, KeyboardInterrupt) as exc:
        write_config(previous)
        if running:
            control("restart")
        raise RuntimeError("Apply failed, previous config restored") from exc


def probe(port):
    conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=6)
    conn.set_tunnel("www.google.com", 443)
    start = perf_counter()
    try:
        conn.request("GET", "/generate_204", headers={"Host": "www.google.com"})
        status = conn.getresponse().status
        return status == 204, f"{(perf_counter() - start) * 1000:.0f} ms  HTTP {status}"
    except TimeoutError:
        reason = "timeout"
    except (OSError, http.client.HTTPException) as exc:
        reason = str(exc) or type(exc).__name__
    finally:
        conn.close()
    return False, f"failed after {(perf_counter() - start) * 1000:.0f} ms  {reason}"


def check_ports(ports, args):
    selected = {p: spec["name"] for p, spec in ports.items()
                if (args.port is None or p == args.port)
                and (args.group is None or spec["name"] == args.group)}
    if not selected:
        raise RuntimeError("Unknown port or group")
    print("Live HTTPS check  https://www.google.com/generate_204", flush=True)
    passed = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for port, (ok, result) in zip(selected, pool.map(probe, selected)):
            print(f"{port}  {selected[port]}  {result}", flush=True)
            passed += ok
    print(f"{passed}/{len(selected)} passed", flush=True)
    return passed == len(selected)


def run(args):
    ports = yaml.safe_load(((SECRETS / "ports.yaml" if LINUX else ROOT / "config/ports.yaml")).read_bytes())
    cmd = args.command
    if cmd in ("check", "test"):
        passed = check_ports(ports, args)
        if cmd == "test":
            sys.exit(0 if passed else 1)
        print("Validating subscription config...", flush=True)
    if cmd in ("start", "stop", "restart"):
        control(cmd)
        print(service_state())
        return
    if cmd in ("update", "reload", "check"):
        sources = yaml.safe_load((SECRETS / "providers.yaml").read_bytes())["providers"]
        defaults = json.loads((SECRETS / "defaults.json").read_bytes())
        config = build(ports, sources, SECRETS, (SECRETS / "controller.key").read_text().strip(), defaults)
        if LINUX:
            dns = (SECRETS / "dns.txt").read_text().strip()
            config["dns"] = {"servers": [{"type": "udp", "tag": "local", "server": dns}]}
            config["route"]["default_domain_resolver"] = "local"
        with tempfile.TemporaryDirectory(dir=SECRETS) as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(config), encoding="ascii")
            core = Path.home() / ".local/bin/sing-box" if LINUX else Path(os.environ["LOCALAPPDATA"]) / SERVICE / "sing-box.exe"
            if not core.is_file():
                raise RuntimeError(f"Missing validation binary: {core}")
            result = subprocess.run([core, "check", "-D", folder, "-c", path],
                                    cwd=folder, capture_output=True, timeout=30)
            if result.returncode:
                raise RuntimeError("sing-box config validation failed")
            if cmd != "check":
                if LINUX and not CONFIG.exists():
                    CONFIG.write_bytes(path.read_bytes())
                else:
                    apply_config(path.read_bytes())
        print("Config OK")
        return
    if cmd == "status" and service_state() != "RUNNING":
        print("Service stopped or unavailable")
        return
    groups = api("/proxies")["proxies"]
    group = args.group
    if args.port:
        group = ports[args.port]["name"]
    if not group:
        if cmd == "select":
            raise RuntimeError("Use --port or --group")
        for port, spec in ports.items():
            name = spec["name"]
            current = "DIRECT" if spec.get("direct") else groups[name]["now"]
            print(f"127.0.0.1:{port}  {name}  ->  {current}")
        return
    if group not in [p["name"] for p in ports.values()]:
        raise RuntimeError("Unknown group")
    g = groups[group]
    if cmd == "select":
        if g["type"].lower() != "selector" or args.name not in g["all"]:
            raise RuntimeError("Choose an existing node on a manual port")
        api("/proxies/" + quote(group, safe=""), {"name":args.name})
        print(group, "->", args.name)
    else:
        for name in g["all"]:
            print("*" if name == g["now"] else "-", name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="status",
                        choices="status nodes select check test update reload start stop restart".split())
    p = parser.add_mutually_exclusive_group()
    p.add_argument("--port", type=int)
    p.add_argument("--group")
    parser.add_argument("--name")
    try:
        run(parser.parse_args())
    except RuntimeError as e:
        sys.exit(str(e))
    except Exception as e:
        sys.exit("Operation failed (" + type(e).__name__ + "). Check service, ports and subscriptions.")


if __name__ == "__main__":
    main()
