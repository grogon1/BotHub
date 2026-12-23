"""Linux resource sampler, adapted from the original BotHub SystemMonitor."""
import collections
import datetime
import os
import shutil
import threading
import time
from typing import Any

def get_server_uptime() -> tuple[int, str]:
    """Read host uptime from /proc/uptime."""
    try:
        with open("/proc/uptime", "r", encoding="utf-8") as f:
            seconds = int(float(f.read().split()[0]))
    except Exception:
        return 0, "unbekannt"

    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0 or days > 0:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return seconds, " ".join(parts)


class SystemMonitor:
    """Lightweight background sampler for host CPU, RAM, disk, net,."""

    def __init__(self, interval: float = 2.0, history_len: int = 30) -> None:
        self.interval = interval
        self._lock = threading.Lock()
        self._cpu_history: collections.deque[float] = collections.deque(maxlen=history_len)
        self._ram_history: collections.deque[float] = collections.deque(maxlen=history_len)
        self._prev_cpu: tuple[int, int] | None = None
        self._prev_net: tuple[float, int, int] | None = None
        self._snapshot: dict[str, Any] = {}
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    @staticmethod
    def _read_cpu_times() -> tuple[int, int]:
        with open("/proc/stat", "r", encoding="utf-8") as f:
            parts = f.readline().split()[1:]
        vals = [int(x) for x in parts]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals)
        return idle, total

    @staticmethod
    def _read_meminfo() -> dict[str, Any]:
        info: dict[str, int] = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                num = v.strip().split()[0]
                if num.isdigit():
                    info[k] = int(num)

        total_kb = info.get("MemTotal", 0)
        avail_kb = info.get("MemAvailable", info.get("MemFree", 0))
        used_kb = max(0, total_kb - avail_kb)
        ram_pct = round((used_kb / total_kb) * 100.0, 1) if total_kb > 0 else 0.0

        swap_total_kb = info.get("SwapTotal", 0)
        swap_free_kb = info.get("SwapFree", 0)
        swap_used_kb = max(0, swap_total_kb - swap_free_kb)
        swap_pct = round((swap_used_kb / swap_total_kb) * 100.0, 1) if swap_total_kb > 0 else 0.0

        kb_to_gb = 1024 * 1024
        return {
            "total_gb": round(total_kb / kb_to_gb, 2),
            "used_gb": round(used_kb / kb_to_gb, 2),
            "pct": ram_pct,
            "swap_total_gb": round(swap_total_kb / kb_to_gb, 2),
            "swap_used_gb": round(swap_used_kb / kb_to_gb, 2),
            "swap_pct": swap_pct,
        }

    @staticmethod
    def _read_net_bytes() -> tuple[int, int]:
        rx_total = 0
        tx_total = 0
        with open("/proc/net/dev", "r", encoding="utf-8") as f:
            lines = f.readlines()[2:]
        for line in lines:
            if ":" not in line:
                continue
            iface, data = line.split(":", 1)
            if iface.strip() == "lo":
                continue
            cols = data.split()
            if len(cols) >= 9:
                rx_total += int(cols[0])
                tx_total += int(cols[8])
        return rx_total, tx_total

    @staticmethod
    def _read_loadavg() -> dict[str, float]:
        try:
            with open("/proc/loadavg", "r", encoding="utf-8") as f:
                p = f.read().split()
            return {
                "load_1m": round(float(p[0]), 2),
                "load_5m": round(float(p[1]), 2),
                "load_15m": round(float(p[2]), 2),
            }
        except Exception:
            return {"load_1m": 0.0, "load_5m": 0.0, "load_15m": 0.0}

    def sample_once(self) -> None:
        now = time.monotonic()

        # CPU %
        cpu_pct = 0.0
        try:
            idle, total = self._read_cpu_times()
            if self._prev_cpu is not None:
                prev_idle, prev_total = self._prev_cpu
                d_total = total - prev_total
                d_idle = idle - prev_idle
                if d_total > 0:
                    cpu_pct = round(max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0)), 1)
            self._prev_cpu = (idle, total)
        except Exception:
            pass

        # RAM & Swap
        mem = self._read_meminfo()

        # Disk /
        du = shutil.disk_usage("/")
        gb = 1024 ** 3
        disk = {
            "total_gb": round(du.total / gb, 1),
            "used_gb": round(du.used / gb, 1),
            "pct": round((du.used / du.total) * 100.0, 1) if du.total > 0 else 0.0,
        }

        # Network RX/TX KB/s
        rx_kbps = 0.0
        tx_kbps = 0.0
        try:
            rx_b, tx_b = self._read_net_bytes()
            if self._prev_net is not None:
                prev_t, prev_rx, prev_tx = self._prev_net
                dt = now - prev_t
                if dt > 0:
                    rx_kbps = round(max(0.0, (rx_b - prev_rx) / dt / 1024.0), 1)
                    tx_kbps = round(max(0.0, (tx_b - prev_tx) / dt / 1024.0), 1)
            self._prev_net = (now, rx_b, tx_b)
        except Exception:
            pass

        cores = os.cpu_count() or 1
        load = self._read_loadavg()
        uptime_seconds, uptime_human = get_server_uptime()

        with self._lock:
            self._cpu_history.append(cpu_pct)
            self._ram_history.append(mem["pct"])
            self._snapshot = {
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "cpu": {
                    "pct": cpu_pct,
                    "cores": cores,
                    "load_1m": load["load_1m"],
                    "load_5m": load["load_5m"],
                    "load_15m": load["load_15m"],
                    "history": list(self._cpu_history),
                },
                "ram": {
                    **mem,
                    "history": list(self._ram_history),
                },
                "disk": disk,
                "network": {
                    "rx_kbps": rx_kbps,
                    "tx_kbps": tx_kbps,
                },
                "uptime": {
                    "seconds": uptime_seconds,
                    "human": uptime_human,
                },
            }

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.sample_once()
            except Exception:
                pass
            self._stop_event.wait(self.interval)

    def start(self) -> None:
        self.sample_once()
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._snapshot)


SYSTEM_MONITOR = SystemMonitor(interval=2.0, history_len=30)
