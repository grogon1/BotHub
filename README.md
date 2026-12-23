# BotHub

**[Project website & interactive demo](https://showcase-gallery.replit.app/)** — explore BotHub in your browser with synthetic demo data, and discover the related [BotControl MCP](https://github.com/grogon1/BotControl-MCP) and [Market Scanner & Paper-Trader](https://github.com/grogon1/Market-Scanner-Paper-Trader) projects.

A lightweight, read-only dashboard for monitoring Linux services and multiple hosts. Built from the original BotHub monitoring service and its responsive dashboard design, adapted into a portable standalone project.

## Demo preview

Illustrated App-mode views generated from the offline demo's synthetic data (not live screenshots).

![BotHub desktop demo](docs/screenshots/bothub-desktop-demo.svg)

<details><summary>Mobile preview</summary>

![BotHub mobile demo](docs/screenshots/bothub-mobile-demo.svg)

</details>

## Features
- Service health from systemd and local HTTP endpoints (status, latency).
- Host CPU, memory, swap, disk, network and uptime sampled from Linux system interfaces.
- Multiple hosts using small read-only agents and explicit SSH port forwards.
- Responsive App and Classic layouts, category/host filters and auto-refresh.
- Offline demo with synthetic metrics, JSON endpoints and privacy-minimized Markdown handoff.
- Python standard library only; no external JavaScript, database, or API key required.

## Quick start

Python 3.10+ and Linux are recommended. The synthetic demo runs without any service probes:

```bash
python3 server.py --demo
```

Open [http://localhost:8800](http://localhost:8800). Use the App/Classic toggle and service filters to explore. All demo data are fictional.

For a real local host:

```bash
cp dashboards.example.json dashboards.json
# Edit dashboards.json for the services you own. Remove unneeded example agents.
python3 server.py --config dashboards.json
```

Use `--port 8802` to choose another listening port. Optionally export `BOT_HUB_CONFIG` and `BOT_HUB_PORT`; these are the only environment options and the example file is not loaded automatically.

## Multi-host setup

The central dashboard and agent share the same executable. On a remote Linux host you administer:

```bash
cp agent.example.json agent.json
# Edit agent.json for explicitly allowed services.
python3 server.py --agent --config agent.json
```

On the central host, establish an authenticated SSH forward using your own account and host:

```bash
ssh -N -L 18801:localhost:8801 user@remote.example
```

Then add `{"host":"remote-node","port":18801}` to the central configuration's `agents` array. BotHub connects only to these loopback ports; no arbitrary remote commands are executed. Host labels are display names, not network addresses.

Configuration fields:

| Field | Meaning |
| --- | --- |
| host | Unique display label for the local node |
| services | Up to 30 entries, each with a unique ID and optional name, category, description |
| unit | Optional systemd .service unit, checked with is-active |
| port, path | Optional local HTTP endpoint, probed with HEAD |
| agents | Up to 8 distinct host labels and loopback forwarding ports |

Each service needs a unit, an HTTP port, or both. When both checks are configured, both must succeed. HTTP success is 2xx or 3xx. An unreachable agent is shown as an unavailable host rather than an invented status.

## Architecture

```text
Browser → central BotHub (loopback)
          ├─ Local read-only checks and resource sampler
          └─ SSH forwarding → remote BotHub agent (loopback)
```

- `GET /api/status`: service list and summary
- `GET /api/system`: host metrics
- `GET /api/changelog`: release notes
- `GET /api/handoff.md`: counts and architecture summary without infrastructure names
- Agent-only `GET /api/snapshot`: local host metrics and service checks

## Security and scope

Designed for trusted local operators. Both server and agent bind to IPv4 loopback only; use SSH forwarding or a carefully configured authenticated reverse proxy for access. Loopback is not a substitute for user authentication on a shared multi-user host. Do not expose a bare BotHub process to the internet. No HTTP write, command execution, arbitrary file-reading or lifecycle endpoints are provided. Do not run as root. The operator controls the config; never accept untrusted config files. See [SECURITY.md](SECURITY.md).

This first public edition intentionally excludes private trading integrations, account data, service lifecycle controls, live deployment settings, process command lines and historical runtime files. It does not claim production adoption or performance outside the tested demo. Feedback and genuine contributions are welcome.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile monitor.py server.py
node --check static/app.js
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines. Licensed under MIT; see [LICENSE](LICENSE).
