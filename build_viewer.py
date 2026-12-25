#!/usr/bin/env python3
"""Build self-contained HTML weather chart viewer from app_template.html + fetched JSON data.

Supports:
  - Full high-res 0.5° mode (default): preserves full 121x151 Int16 GFS dataset.
  - Compact artifact mode (--compact): downsamples to 1.0° Uint8 delta+gzip (5 steps: 00h/12h/24h/48h/72h)
    and simplifies coastlines so the entire standalone HTML is ~650 KB for fast iframe previews.
"""

import argparse
import base64
import gzip
import json
from pathlib import Path

import numpy as np

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def _decode_i16(b64: str, scale: float, offset: float, nlat: int, nlon: int) -> np.ndarray:
    raw = gzip.decompress(base64.b64decode(b64))
    deltas = np.frombuffer(raw, dtype="<i2")
    q = np.cumsum(deltas, dtype=np.int64).astype(np.int16)
    return (q * scale + offset).reshape(nlat, nlon)


def _encode_u8_delta(arr2d: np.ndarray):
    sub = arr2d[::2, ::2]  # 0.5° -> 1.0° (61 x 76)
    vmin = float(sub.min())
    vmax = float(sub.max())
    if vmax - vmin < 1e-6:
        vmax = vmin + 1.0
    q = np.rint((sub - vmin) / (vmax - vmin) * 255.0).clip(0, 255).astype(np.uint8)
    flat = q.ravel()
    deltas = np.empty_like(flat)
    deltas[0] = flat[0]
    deltas[1:] = np.subtract(flat[1:], flat[:-1], dtype=np.uint8)
    comp = gzip.compress(deltas.tobytes(), compresslevel=9)
    return [round(vmin, 3), round(vmax, 3), base64.b64encode(comp).decode("ascii")]


def _simplify_ring(ring, tol: float = 0.14):
    if not ring:
        return ring
    out = [[round(ring[0][0], 2), round(ring[0][1], 2)]]
    for p in ring[1:]:
        if abs(p[0] - out[-1][0]) >= tol or abs(p[1] - out[-1][1]) >= tol:
            out.append([round(p[0], 2), round(p[1], 2)])
    end = [round(ring[-1][0], 2), round(ring[-1][1], 2)]
    if len(out) >= 2 and out[-1] != end:
        out.append(end)
    return out


def make_compact_payloads(geo: dict, gfs: dict):
    m = gfs["meta"]
    nlat, nlon = m["nlat"], m["nlon"]
    scales = m["scales"]

    # Keep 5 synoptic milestones: 00h, 12h, 24h, 48h, 72h
    target_fhrs = {0, 12, 24, 48, 72}
    compact_steps = []
    for s in gfs["steps"]:
        if s["fhr"] not in target_fhrs:
            continue
        cfields = {}
        for k, b64 in s["fields"].items():
            sc, off = scales[k]
            arr = _decode_i16(b64, sc, off, nlat, nlon)
            cfields[k] = _encode_u8_delta(arr)
        compact_steps.append({
            "fhr": s["fhr"],
            "valid_utc": s["valid_utc"],
            "valid_cst": s["valid_cst"],
            "centers": s.get("centers", []),
            "fronts": s.get("fronts", []),
            "fields": cfields,
        })

    new_meta = dict(m)
    new_meta["model"] = "NOAA GFS 1.0° (Compact)"
    new_meta["nlat"] = (nlat + 1) // 2
    new_meta["nlon"] = (nlon + 1) // 2
    new_meta["dlat"] = m["dlat"] * 2.0
    new_meta["dlon"] = m["dlon"] * 2.0
    new_meta.pop("scales", None)

    compact_gfs = {"meta": new_meta, "steps": compact_steps}
    compact_geo = {
        "land": [r for r in (_simplify_ring(p, 0.14) for p in geo["land"]) if len(r) >= 4],
        "borders": [r for r in (_simplify_ring(p, 0.14) for p in geo["borders"]) if len(r) >= 2],
        "cities": geo["cities"],
    }
    return compact_geo, compact_gfs


def build(output_path: Path, compact: bool = False):
    tpl = (BASE_DIR / "app_template.html").read_text(encoding="utf-8")
    geo_text = (DATA_DIR / "east_asia_geo.json").read_text(encoding="utf-8")
    gfs_text = (DATA_DIR / "gfs_east_asia.json").read_text(encoding="utf-8")

    if compact:
        geo_obj, gfs_obj = make_compact_payloads(json.loads(geo_text), json.loads(gfs_text))
        geo_text = json.dumps(geo_obj, separators=(",", ":"), ensure_ascii=False)
        gfs_text = json.dumps(gfs_obj, separators=(",", ":"), ensure_ascii=False)

    html = tpl.replace("/*__GEO_DATA__*/null", geo_text, 1).replace("/*__GFS_DATA__*/null", gfs_text, 1)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")
    mode = "compact 1.0°" if compact else "full 0.5°"
    print(f"[BUILD] Wrote {mode} viewer: {output_path} ({output_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", nargs="?", default=str(BASE_DIR / "index.html"))
    parser.add_argument("--compact", action="store_true", help="Build compact <750 KB HTML artifact")
    args = parser.parse_args()
    build(Path(args.output), compact=args.compact)
