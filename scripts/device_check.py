"""Faz 2A: salt-okunur donanım/cihaz algılama (mikrofon/hoparlör/monitör/Tk/sistem).

Hiçbir ses akışı açmaz, ses kaydetmez/çalmaz, ekran görüntüsü almaz, pencere açmaz (``--tk-smoke``
verilmedikçe), ağ/API çağrısı yapmaz. Sonuç "algılandı"dır; çalışma doğrulaması DEĞİLDİR:
gerçek mikrofon/hoparlör/çift monitör testi Faz 2B'de kullanıcıyla yapılır (durum NOT_VERIFIED).

Kullanım:  python scripts/device_check.py [--json] [--tk-smoke]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

NOT_VERIFIED_NOTE = "algılandı; gerçek kullanım testi yapılmadı (NOT_VERIFIED)"


def check_monitors() -> dict:
    from engines.system.monitors import list_monitors

    monitors = list_monitors()
    return {"status": "DETECTED" if monitors else "NONE",
            "count": len(monitors), "primary_count": sum(1 for m in monitors if m.primary),
            "monitors": [{"index": m.index, "primary": m.primary, "size": [m.width, m.height],
                          "origin": [m.left, m.top], "scale": m.scale} for m in monitors],
            "note": NOT_VERIFIED_NOTE}


def check_audio() -> dict:
    try:
        import pyaudiowpatch as pyaudio  # type: ignore[import-not-found]
    except ImportError:
        import pyaudio  # type: ignore[import-not-found,no-redef]

    pa = pyaudio.PyAudio()
    try:
        inputs, outputs, loopbacks = [], [], []
        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)
            entry = {"index": i, "name": str(info.get("name", "?")), "host_api": info.get("hostApi"),
                     "default_rate": int(info.get("defaultSampleRate", 0))}
            if info.get("isLoopbackDevice"):
                loopbacks.append(entry)
            elif int(info.get("maxInputChannels", 0) or 0) > 0:
                inputs.append(entry)
            elif int(info.get("maxOutputChannels", 0) or 0) > 0:
                outputs.append(entry)

        def default(kind: str):
            try:
                info = getattr(pa, f"get_default_{kind}_device_info")()
                return str(info.get("name", "?"))
            except Exception:
                return None

        return {"status": "DETECTED" if inputs and outputs else "INCOMPLETE",
                "inputs": len(inputs), "outputs": len(outputs), "loopbacks": len(loopbacks),
                "default_input": default("input"), "default_output": default("output"),
                "input_devices": inputs, "output_devices": outputs, "note": NOT_VERIFIED_NOTE}
    finally:
        pa.terminate()


def check_tk(smoke: bool = False) -> dict:
    import tkinter

    result: dict = {"status": "DETECTED", "tk_version": tkinter.TkVersion, "note": NOT_VERIFIED_NOTE}
    if smoke:  # kısa süreli, gizli pencere: açılış/kapanış
        root = tkinter.Tk()
        try:
            root.withdraw()
            root.update_idletasks()
            result["dpi_scaling"] = float(root.tk.call("tk", "scaling"))
            result["smoke"] = "OK"
        finally:
            root.destroy()
        result["note"] = "gizli pencere açılıp kapandı; görünür HUD/çift monitör yerleşimi NOT_VERIFIED"
    return result


def check_system() -> dict:
    import psutil

    vm = psutil.virtual_memory()
    return {"status": "DETECTED", "cpu_logical": psutil.cpu_count(logical=True),
            "cpu_physical": psutil.cpu_count(logical=False), "ram_gb": round(vm.total / 2**30, 1),
            "os": sys.platform, "python": sys.version.split()[0]}


def run_checks(smoke: bool = False, collectors: dict[str, Callable[[], dict]] | None = None) -> dict:
    collectors = collectors or {"system": check_system, "monitors": check_monitors,
                                "audio": check_audio, "tk": lambda: check_tk(smoke)}
    report: dict = {}
    for name, fn in collectors.items():
        try:
            report[name] = fn()
        except Exception as exc:  # her bölüm bağımsız; biri düşse diğerleri raporlanır
            report[name] = {"status": "ERROR", "error": type(exc).__name__}
    return report


def render(report: dict) -> str:
    lines = []
    for name, section in report.items():
        extra = {k: v for k, v in section.items() if k in ("count", "inputs", "outputs", "tk_version", "ram_gb")}
        lines.append(f"{name:<9} {section.get('status')}  {extra if extra else ''}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Salt-okunur cihaz algılama")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--tk-smoke", action="store_true", help="gizli Tk penceresi açıp kapat")
    args = parser.parse_args(argv)
    report = run_checks(smoke=args.tk_smoke)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render(report))
    return 1 if any(s.get("status") == "ERROR" for s in report.values()) else 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    sys.exit(main())
