"""Real-time system status (CPU, RAM, disks, network, battery, top processes, GPU)."""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field

import psutil

from actions.proc import run_cancellable


@dataclass
class GpuInfo:
    name: str
    util: float
    mem_used: float
    mem_total: float
    temp: float | None = None


@dataclass
class Snapshot:
    cpu: float
    cpu_cores: int
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    disks: list[tuple[str, float, float]] = field(default_factory=list)  # mount, used_gb, total_gb
    net_down_kbs: float = 0.0
    net_up_kbs: float = 0.0
    battery: float | None = None
    charging: bool | None = None
    top: list[tuple[str, float, float]] = field(default_factory=list)  # name, cpu%, ram MB
    gpus: list[GpuInfo] = field(default_factory=list)


def read_gpus() -> list[GpuInfo]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        result = run_cancellable(
            [exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"], timeout=5)
    except OSError:
        return []
    if result.returncode != 0:
        return []
    gpus = []
    for line in result.stdout.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 4:
            try:
                gpus.append(GpuInfo(parts[0], float(parts[1]), float(parts[2]), float(parts[3]),
                                    float(parts[4]) if len(parts) > 4 and parts[4].replace(".", "").isdigit() else None))
            except ValueError:
                pass
    return gpus


def snapshot(top_n: int = 5, net_sample_s: float = 0.4, with_gpu: bool = True) -> Snapshot:
    net0 = psutil.net_io_counters()
    t0 = time.monotonic()
    psutil.cpu_percent(None)
    procs = []
    for proc in psutil.process_iter(["name", "memory_info"]):
        try:
            proc.cpu_percent(None)
            procs.append(proc)
        except psutil.Error:
            pass
    time.sleep(net_sample_s)
    cpu = psutil.cpu_percent(None)
    elapsed = max(0.05, time.monotonic() - t0)
    net1 = psutil.net_io_counters()
    mem = psutil.virtual_memory()
    rows = []
    for proc in procs:
        try:
            rows.append((proc.info["name"] or "?", proc.cpu_percent(None) / max(1, psutil.cpu_count() or 1),
                         (proc.info["memory_info"].rss if proc.info["memory_info"] else 0) / 2**20))
        except psutil.Error:
            pass
    rows.sort(key=lambda r: (r[1], r[2]), reverse=True)
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            disks.append((part.mountpoint, usage.used / 2**30, usage.total / 2**30))
        except (PermissionError, OSError):
            pass
    battery = psutil.sensors_battery()
    return Snapshot(
        cpu=cpu, cpu_cores=psutil.cpu_count(logical=True) or 0, ram_percent=mem.percent,
        ram_used_gb=mem.used / 2**30, ram_total_gb=mem.total / 2**30, disks=disks,
        net_down_kbs=(net1.bytes_recv - net0.bytes_recv) / 1024 / elapsed,
        net_up_kbs=(net1.bytes_sent - net0.bytes_sent) / 1024 / elapsed,
        battery=battery.percent if battery else None, charging=battery.power_plugged if battery else None,
        top=rows[:top_n], gpus=read_gpus() if with_gpu else [],
    )


def format_status(s: Snapshot) -> str:
    lines = [f"CPU %{s.cpu:.0f} ({s.cpu_cores} çekirdek), RAM %{s.ram_percent:.0f} "
             f"({s.ram_used_gb:.1f}/{s.ram_total_gb:.1f} GB)"]
    lines += [f"GPU {g.name}: %{g.util:.0f}, VRAM {g.mem_used:.0f}/{g.mem_total:.0f} MB"
              + (f", {g.temp:.0f}°C" if g.temp is not None else "") for g in s.gpus]
    if not s.gpus:
        lines.append("GPU kullanımı okunamadı (nvidia-smi yok; donanım adı için hardware_inventory kullan).")
    lines.append("Diskler: " + "; ".join(f"{m} {u:.0f}/{t:.0f} GB" for m, u, t in s.disks))
    lines.append(f"Ağ: ↓{s.net_down_kbs:.0f} KB/s ↑{s.net_up_kbs:.0f} KB/s")
    if s.battery is not None:
        lines.append(f"Pil %{s.battery:.0f}" + (" (şarjda)" if s.charging else ""))
    lines.append("En yoğun süreçler: " + ", ".join(f"{n} (CPU %{c:.0f}, {m:.0f} MB)" for n, c, m in s.top))
    return "\n".join(lines)
