"""Read-only Windows hardware inventory with graceful field-level fallbacks."""

from __future__ import annotations

import json
import subprocess
from typing import Any


POWERSHELL_SCRIPT = r'''
$ErrorActionPreference = "SilentlyContinue"

function Decode-Edid([object]$value) {
    if ($null -eq $value) { return "" }
    $chars = foreach ($item in $value) {
        $number = [int]$item
        if ($number -ne 0) { [char]$number }
    }
    return (-join $chars).Trim()
}

$cpu = @(Get-CimInstance Win32_Processor | ForEach-Object {
    [pscustomobject]@{
        name = [string]$_.Name
        manufacturer = [string]$_.Manufacturer
        physical_cores = $_.NumberOfCores
        logical_processors = $_.NumberOfLogicalProcessors
        max_mhz = $_.MaxClockSpeed
        current_mhz = $_.CurrentClockSpeed
    }
})

$computer = @(Get-CimInstance Win32_ComputerSystem | Select-Object -First 1 | ForEach-Object {
    [pscustomobject]@{ total_memory_bytes = $_.TotalPhysicalMemory }
})

$board = @(Get-CimInstance Win32_BaseBoard | ForEach-Object {
    [pscustomobject]@{
        manufacturer = [string]$_.Manufacturer
        product = [string]$_.Product
        version = [string]$_.Version
    }
})

$bios = @(Get-CimInstance Win32_BIOS | Select-Object -First 1 | ForEach-Object {
    [pscustomobject]@{
        manufacturer = [string]$_.Manufacturer
        version = [string]$_.SMBIOSBIOSVersion
        release_date = [string]$_.ReleaseDate
    }
})

$gpu = @(Get-CimInstance Win32_VideoController | ForEach-Object {
    [pscustomobject]@{
        name = [string]$_.Name
        adapter_ram_bytes = $_.AdapterRAM
        driver_version = [string]$_.DriverVersion
        video_mode = [string]$_.VideoModeDescription
    }
})

$memory = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object {
    [pscustomobject]@{
        capacity_bytes = $_.Capacity
        speed_mhz = $_.Speed
        manufacturer = [string]$_.Manufacturer
        part_number = [string]$_.PartNumber
        locator = [string]$_.DeviceLocator
    }
})

$physical_disks = @(Get-PhysicalDisk | ForEach-Object {
    [pscustomobject]@{
        name = [string]$_.FriendlyName
        size_bytes = $_.Size
        media_type = [string]$_.MediaType
        health = [string]$_.HealthStatus
        operational_status = ((@($_.OperationalStatus) | ForEach-Object { [string]$_ }) -join ", ")
    }
})

$disks = @(Get-CimInstance Win32_DiskDrive | ForEach-Object {
    [pscustomobject]@{
        model = [string]$_.Model
        size_bytes = $_.Size
        interface_type = [string]$_.InterfaceType
        media_type = [string]$_.MediaType
    }
})

$monitors = @(Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorID | ForEach-Object {
    [pscustomobject]@{
        manufacturer = Decode-Edid $_.ManufacturerName
        model = Decode-Edid $_.UserFriendlyName
    }
})

$os = @(Get-CimInstance Win32_OperatingSystem | Select-Object -First 1 | ForEach-Object {
    [pscustomobject]@{
        caption = [string]$_.Caption
        version = [string]$_.Version
        build = [string]$_.BuildNumber
        architecture = [string]$_.OSArchitecture
    }
})

[pscustomobject]@{
    cpu = $cpu
    computer = $computer
    motherboard = $board
    bios = $bios
    gpu = $gpu
    memory = $memory
    physical_disks = $physical_disks
    disks = $disks
    monitors = $monitors
    operating_system = $os
} | ConvertTo-Json -Depth 6 -Compress
'''


def _as_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _text(value: Any, default: str = "Bilinmiyor") -> str:
    text = str(value or "").strip()
    return text or default


def _gb(value: Any) -> str:
    number = _number(value) / (1024 ** 3)
    return f"{number:.1f} GB" if number > 0 else "Bilinmiyor"


def _run_inventory_query() -> dict[str, Any]:
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                POWERSHELL_SCRIPT,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=18,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"Windows donanım sorgusu başlatılamadı: {type(exc).__name__}") from exc

    if completed.returncode != 0:
        raise RuntimeError("Windows donanım sorgusu başarısız oldu.")
    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("Windows donanım yanıtı çözümlenemedi.") from exc
    return payload if isinstance(payload, dict) else {}


def format_hardware_inventory(data: dict[str, Any]) -> str:
    """Format a CIM payload without exposing hardware serial numbers."""
    sections: list[str] = []

    cpu_lines = []
    for item in _as_list(data.get("cpu")):
        cores = _text(item.get("physical_cores"), "?")
        threads = _text(item.get("logical_processors"), "?")
        current = _text(item.get("current_mhz"), "?")
        cpu_lines.append(
            f"{_text(item.get('name'))} — {cores} fiziksel çekirdek, "
            f"{threads} iş parçacığı, {current} MHz anlık"
        )
    sections.append("İşlemci: " + "; ".join(cpu_lines or ["Bilinmiyor"]))

    boards = _as_list(data.get("motherboard"))
    board = boards[0] if boards else {}
    bios_items = _as_list(data.get("bios"))
    bios = bios_items[0] if bios_items else {}
    sections.append(
        "Anakart: "
        + f"{_text(board.get('manufacturer'))} {_text(board.get('product'))}; "
        + f"BIOS {_text(bios.get('version'))}"
    )

    gpu_lines = []
    for item in _as_list(data.get("gpu")):
        gpu_lines.append(
            f"{_text(item.get('name'))}, VRAM {_gb(item.get('adapter_ram_bytes'))}, "
            f"sürücü {_text(item.get('driver_version'))}"
        )
    sections.append("Ekran kartı: " + "; ".join(gpu_lines or ["Bilinmiyor"]))

    memory_lines = []
    for item in _as_list(data.get("memory")):
        speed = _text(item.get("speed_mhz"), "?")
        manufacturer = _text(item.get("manufacturer"), "Üretici bilinmiyor")
        locator = _text(item.get("locator"), "Yuva bilinmiyor")
        memory_lines.append(f"{locator}: {_gb(item.get('capacity_bytes'))}, {speed} MHz, {manufacturer}")
    total_bytes = sum(_number(item.get("capacity_bytes")) for item in _as_list(data.get("memory")))
    total_text = _gb(total_bytes) if total_bytes else _gb((_as_list(data.get("computer")) or [{}])[0].get("total_memory_bytes"))
    sections.append(
        f"RAM: toplam {total_text}"
        + ("; modüller: " + "; ".join(memory_lines) if memory_lines else "; modül bilgisi yok")
    )

    disk_lines = []
    for item in _as_list(data.get("physical_disks")) or _as_list(data.get("disks")):
        health = item.get("health")
        health_text = f", sağlık {_text(health)}" if health else ""
        disk_lines.append(
            f"{_text(item.get('name') or item.get('model'))}, {_gb(item.get('size_bytes'))}, "
            f"{_text(item.get('media_type'))}{health_text}"
        )
    sections.append("Diskler: " + "; ".join(disk_lines or ["Bilinmiyor"]))

    monitor_lines = []
    for item in _as_list(data.get("monitors")):
        monitor_lines.append(f"{_text(item.get('manufacturer'))} {_text(item.get('model'))}")
    sections.append("Monitörler: " + "; ".join(monitor_lines or ["Bilinmiyor"]))

    os_items = _as_list(data.get("operating_system"))
    os_info = os_items[0] if os_items else {}
    sections.append(
        "İşletim sistemi: "
        + f"{_text(os_info.get('caption'))}, sürüm {_text(os_info.get('version'))}, "
        + f"yapı {_text(os_info.get('build'))}, {_text(os_info.get('architecture'))}"
    )
    sections.append("Not: Seri numaraları ve kişisel tanımlayıcılar varsayılan rapora dahil edilmedi.")
    return "\n".join(sections)


def get_hardware_inventory() -> str:
    try:
        return format_hardware_inventory(_run_inventory_query())
    except Exception as exc:
        return f"Donanım envanteri alınamadı: {exc}"
