"""Export a cut list as Final Cut Pro 7 XML (xmeml v4), importable by Premiere Pro.

NOTE: structure is validated by our tests (well-formed, frame math), but import into
Premiere itself has NOT been verified in this environment.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote


def _frames(seconds: float, fps: int) -> int:
    return int(round(seconds * fps))


def build_fcpxml(name: str, clips: list[tuple[str, float, float]], *, fps: int = 30,
                 width: int = 1920, height: int = 1080) -> str:
    """clips: (source_path, in_seconds, out_seconds). Placed back-to-back on V1."""
    if not clips:
        raise ValueError("En az bir klip gerekli.")
    root = ET.Element("xmeml", version="4")
    seq = ET.SubElement(root, "sequence", id="sequence-1")
    ET.SubElement(seq, "name").text = name
    total = 0
    rate = ET.SubElement(seq, "rate")
    ET.SubElement(rate, "timebase").text = str(fps)
    ET.SubElement(rate, "ntsc").text = "FALSE"
    media = ET.SubElement(seq, "media")
    video = ET.SubElement(media, "video")
    fmt = ET.SubElement(ET.SubElement(video, "format"), "samplecharacteristics")
    ET.SubElement(fmt, "width").text = str(width)
    ET.SubElement(fmt, "height").text = str(height)
    track = ET.SubElement(video, "track")
    for i, (path, t_in, t_out) in enumerate(clips, 1):
        if t_out <= t_in or t_in < 0:
            raise ValueError(f"Klip {i}: geçersiz aralık.")
        dur = _frames(t_out - t_in, fps)
        item = ET.SubElement(track, "clipitem", id=f"clipitem-{i}")
        ET.SubElement(item, "name").text = Path(path).name
        ET.SubElement(item, "duration").text = str(dur)
        ET.SubElement(item, "start").text = str(total)
        ET.SubElement(item, "end").text = str(total + dur)
        ET.SubElement(item, "in").text = str(_frames(t_in, fps))
        ET.SubElement(item, "out").text = str(_frames(t_out, fps))
        f = ET.SubElement(item, "file", id=f"file-{i}")
        ET.SubElement(f, "name").text = Path(path).name
        ET.SubElement(f, "pathurl").text = "file://localhost/" + quote(str(Path(path).resolve()).replace("\\", "/"))
        total += dur
    ET.SubElement(seq, "duration").text = str(total)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="unicode")
