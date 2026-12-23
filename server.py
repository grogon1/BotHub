#!/usr/bin/env python3
"""Read-only BotHub dashboard for local and SSH-forwarded Linux hosts."""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import http.client
import http.server
import ipaddress
import json
import os
import pathlib
import re
import subprocess
import time
from urllib.parse import urlsplit

from monitor import SystemMonitor

ROOT = pathlib.Path(__file__).resolve().parent
LIMIT = 1024 * 1024
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@:-]{0,127}\.service\Z")
PATH = re.compile(r"/[A-Za-z0-9_./~%-]*\Z")
LOOPBACK = str(ipaddress.IPv4Address(0x7f000001))  # Fixed IPv4 loopback, never a deployment address.


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def port_number(v):
    if type(v) is not int or not 1 <= v <= 65535:
        raise ValueError("Port must be an integer in 1..65535")
    return v


def validate_config(c):
    if not isinstance(c, dict) or set(c) - {"host", "services", "agents"}:
        raise ValueError("Expected host, services and agents")
    host = c.get("host", "local")
    if not isinstance(host, str) or not ID.fullmatch(host):
        raise ValueError("Invalid host label")
    services, agents = c.get("services", []), c.get("agents", [])
    if not isinstance(services, list) or not isinstance(agents, list) or len(services) > 30 or len(agents) > 8:
        raise ValueError("At most 30 local services and 8 agents")
    ids = set()
    for s in services:
        if not isinstance(s, dict) or set(s) - {"id", "name", "category", "description", "unit", "port", "path"}:
            raise ValueError("Unknown service fields")
        key = s.get("id")
        if not isinstance(key, str) or not ID.fullmatch(key) or key in ids:
            raise ValueError("Invalid or duplicate service ID")
        ids.add(key)
        for k in ("name", "category", "description"):
            if k in s and (not isinstance(s[k], str) or len(s[k]) > 200):
                raise ValueError("Invalid text field")
        if "unit" not in s and "port" not in s:
            raise ValueError("Service must have a unit or port")
        if "unit" in s and (not isinstance(s["unit"], str) or not UNIT.fullmatch(s["unit"])):
            raise ValueError("Invalid systemd service unit")
        if "port" in s:
            port_number(s["port"])
        path = s.get("path", "/")
        if not isinstance(path, str) or not PATH.fullmatch(path) or path.startswith("//") or len(path) > 300:
            raise ValueError("Invalid HTTP path")
    hosts = {host}
    for a in agents:
        if not isinstance(a, dict) or set(a) != {"host", "port"}:
            raise ValueError("Agent must contain host label and loopback port")
        label = a["host"]
        if not isinstance(label, str) or not ID.fullmatch(label) or label in hosts:
            raise ValueError("Invalid or duplicate agent host")
        hosts.add(label)
        port_number(a["port"])
    return c


def load_config(path):
    with open(path, encoding="utf-8") as f:
        return validate_config(json.load(f))


def probe_http(port, path="/"):
    t0 = time.monotonic()
    conn = http.client.HTTPConnection(LOOPBACK, port, timeout=1.5)
    try:
        conn.request("HEAD", path)
        rsp = conn.getresponse()
        return rsp.status, round((time.monotonic() - t0) * 1000, 1)
    except (OSError, http.client.HTTPException):
        return None, None
    finally:
        conn.close()


def probe_unit(unit):
    try:
        proc = subprocess.run(["systemctl", "is-active", "--", unit],
                              capture_output=True, timeout=1.5, text=True, check=False)
        result = proc.stdout.strip()
        return result if result in {"active", "inactive", "failed", "activating", "deactivating", "reloading"} else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def check_service(entry, host):
    """Fixed read-only checks, never execute a command supplied by an HTTP client."""
    unit = probe_unit(entry["unit"]) if "unit" in entry else None
    code, latency = probe_http(entry["port"], entry.get("path", "/")) if "port" in entry else (None, None)
    conditions = ([unit == "active"] if "unit" in entry else []) + ([code is not None and 200 <= code < 400] if "port" in entry else [])
    return {
        "id": entry["id"], "name": entry.get("name", entry["id"]),
        "description": entry.get("description", ""), "category": entry.get("category", "Services"),
        "host": host, "online": all(conditions), "service_status": unit,
        "http_code": code, "latency_ms": latency,
    }


def demo_snapshot(host, n):
    # Synthetic data only. No local probes or network calls in demo mode.
    return {"timestamp": now(), "cpu": {"pct": 17+n*11, "cores": 4, "history": [12, 27, 21, 33, 17+n*11]},
            "ram": {"pct": 41+n*8, "used_gb": 3.3+n*.5, "total_gb": 8, "history": [35, 38, 42, 41+n*8]},
            "disk": {"pct": 23+n*9, "used_gb": 23+n*9, "total_gb": 100},
            "network": {"rx_kbps": 11+n, "tx_kbps": 5+n},
            "uptime": {"human": f"{8+n}d 4h", "seconds": (8+n)*86400+14400}}


def demo_data():
    hosts = {"node-a": demo_snapshot("node-a", 0), "node-b": demo_snapshot("node-b", 1)}
    services = [
        {"id": "collector", "name": "Event collector", "description": "Synthetic ingestion worker", "category": "Workers", "host": "node-a", "online": True, "service_status": "active", "http_code": None, "latency_ms": None},
        {"id": "api", "name": "Dashboard API", "description": "Synthetic HTTP endpoint", "category": "Web", "host": "node-a", "online": True, "service_status": "active", "http_code": 200, "latency_ms": 8.4},
        {"id": "worker", "name": "Queue worker", "description": "Synthetic background job", "category": "Workers", "host": "node-b", "online": False, "service_status": "inactive", "http_code": None, "latency_ms": None},
        {"id": "metrics", "name": "Metrics API", "description": "Synthetic health endpoint", "category": "Web", "host": "node-b", "online": True, "service_status": None, "http_code": 204, "latency_ms": 4.1},
    ]
    return hosts, services


def fetch_agent(agent):
    # Only an operator-configured loopback TCP port (typically SSH forwarding).
    # No redirect following, DNS, proxy, user-controlled URL or arbitrary path.
    conn = http.client.HTTPConnection(LOOPBACK, agent["port"], timeout=2.0)
    try:
        conn.request("GET", "/api/snapshot")
        rsp = conn.getresponse()
        if rsp.status != 200:
            return {}, []
        raw = rsp.read(LIMIT + 1)
        if len(raw) > LIMIT:
            return {}, []
        data = json.loads(raw)
        system, services = data["system"], data["services"]
        if not isinstance(system, dict) or not isinstance(services, list) or len(services) > 30:
            return {}, []
        checked = []
        for s in services:
            if not isinstance(s, dict) or not isinstance(s.get("id"), str) or not ID.fullmatch(s["id"]):
                return {}, []
            clean = {k: s.get(k) for k in ("id", "name", "description", "category", "online", "service_status", "http_code", "latency_ms")}
            clean["online"] = clean["online"] is True
            clean["host"] = agent["host"]
            checked.append(clean)
        return system, checked
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError):
        return {}, []
    finally:
        conn.close()


class App:
    def __init__(self, config, *, demo=False, agent=False):
        self.config = validate_config(config)
        self.demo, self.agent = demo, agent
        self.monitor = None if demo else SystemMonitor()
        if self.monitor is not None:
            self.monitor.start()

    def close(self):
        if self.monitor is not None:
            self.monitor.stop()

    def snapshot(self):
        if self.demo:
            hosts, services = demo_data()
            return {"system": hosts["node-a"], "services": [s for s in services if s["host"] == "node-a"]}
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            rows = list(pool.map(lambda s: check_service(s, self.config.get("host", "local")), self.config.get("services", [])))
        return {"system": self.monitor.get_snapshot(), "services": rows}

    def aggregate(self):
        if self.demo:
            return demo_data()
        local = self.snapshot()
        hosts = {self.config.get("host", "local"): local["system"]}
        services = local["services"]
        agents = self.config.get("agents", [])
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for a, (system, rows) in zip(agents, pool.map(fetch_agent, agents)):
                hosts[a["host"]] = system or None
                services.extend(rows)
        return hosts, services

    def get(self, path):
        if self.agent:
            return self.snapshot() if path == "/api/snapshot" else None
        if path in {"/api/status", "/api/system", "/api/handoff.md"}:
            hosts, rows = self.aggregate()
            if path == "/api/system":
                return {"servers": hosts, "demo": self.demo}
            summary = {"total": len(rows), "online": sum(bool(r["online"]) for r in rows)}
            summary["offline"] = summary["total"] - summary["online"]
            if path == "/api/status":
                return {"bots": rows, "summary": summary, "checked_at": now(), "demo": self.demo}
            # Deliberately omit infrastructure names, ports, addresses, config and logs.
            return "# BotHub handoff\n\n" + ("Synthetic demo.\n\n" if self.demo else "") + \
                f"Hosts reachable: {sum(x is not None for x in hosts.values())}/{len(hosts)}\n\n" + \
                f"Services online: {summary['online']}/{summary['total']}\n\n" + \
                "BotHub is a read-only Linux resource and service monitor.\n"
        if path == "/api/changelog":
            return [{"version": "0.1.0", "summary": "Portable dashboard, demo, loopback agents"}]
        return None


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # Avoid logging untrusted request paths.

    def reply(self, status, body, mime, *, head=False):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def serve(self, head=False):
        # Reject cross-origin Host headers (including DNS rebinding).
        expected = f"{LOOPBACK}:{self.server.server_port}"
        if self.headers.get("Host") not in {expected, f"localhost:{self.server.server_port}"}:
            self.reply(403, b"Invalid Host", "text/plain", head=head)
            return
        path = urlsplit(self.path).path
        if not self.server.app.agent and path in {"/", "/app.js", "/style.css"}:
            name = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css"}[path]
            mime = {"/": "text/html", "/app.js": "text/javascript", "/style.css": "text/css"}[path]
            self.reply(200, (ROOT / "static" / name).read_bytes(), mime + "; charset=utf-8", head=head)
            return
        try:
            result = self.server.app.get(path)
        except Exception:
            self.reply(500, b"Status collection failed", "text/plain", head=head)
            return
        if result is None:
            self.reply(404, b"Not found", "text/plain", head=head)
        elif isinstance(result, str):
            self.reply(200, result.encode(), "text/markdown; charset=utf-8", head=head)
        else:
            self.reply(200, json.dumps(result, allow_nan=False).encode(), "application/json", head=head)

    def do_GET(self):
        self.serve()

    def do_HEAD(self):
        self.serve(head=True)

    def do_POST(self):
        self.reply(405, b"Read only", "text/plain")

    do_PUT = do_PATCH = do_DELETE = do_POST


def make_server(app, port=8800):
    server = http.server.ThreadingHTTPServer((LOOPBACK, port), Handler)
    server.app = app
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=pathlib.Path, default=os.environ.get("BOT_HUB_CONFIG") or None)
    parser.add_argument("--port", type=int, default=os.environ.get("BOT_HUB_PORT") or None)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--agent", action="store_true")
    args = parser.parse_args()
    if args.demo == bool(args.config):
        parser.error("Choose either --demo or --config")
    c = {"host": "local"} if args.demo else load_config(args.config)
    if args.agent and c.get("agents"):
        parser.error("Agent config must not contain other agents")
    port = args.port if args.port is not None else (8801 if args.agent else 8800)
    port_number(port)
    app = App(c, demo=args.demo, agent=args.agent)
    try:
        with make_server(app, port) as server:
            print(f"BotHub listening on http://localhost:{port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()


if __name__ == "__main__":
    main()
