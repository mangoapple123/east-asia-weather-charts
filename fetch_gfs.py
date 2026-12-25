#!/usr/bin/env python3
"""
East Asia Synoptic Weather Chart Data Fetcher (NOAA GFS 0.5° via NOMADS)
Automatically detects the newest NOAA GFS cycle as soon as its initial analysis (f000)
is published on NOMADS, downloads all available forecast hours in [0, 6, 12, 24, 36, 48, 72],
computes meteorological diagnostics (theta-e, vorticity, divergence, thickness, H/L centers),
and exports compact compressed data + East Asia vector coastlines.
"""

import base64
import gzip
import json
import math
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests
from scipy.ndimage import gaussian_filter, maximum_filter, minimum_filter

try:
    import eccodes
except ImportError:
    eccodes = None

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

NOMADS_FILTER_URL = "https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p50.pl"

# Subregion covering the entire CWA ASAS rectangular LCC frame with buffer (0°N–65°N, 60°E–180°E)
SUBREGION = {
    "leftlon": 60,
    "rightlon": 180,
    "toplat": 65,
    "bottomlat": 0,
}

# CWA ASAS standard basemap framing (LCC lon0=123°E, phi1=20°N, phi2=50°N)
PLOT_DOMAIN = {
    "lon0": 123,
    "phi1": 20,
    "phi2": 50,
    "lon_w": 85.5,
    "lon_e": 161.5,
    "lat_s": 4.5,
    "lat_n": 56.5,
}

# Target forecast hours (f000 is the initial analysis field)
FORECAST_HOURS = [0, 6, 12, 24, 36, 48, 72]

NE_LAND_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_land.geojson"
NE_BORDERS_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_boundary_lines_land.geojson"


def probe_latest_gfs_cycle():
    """Find the newest NOAA GFS 0.5° cycle that already has at least f000 (initial field).

    Returns (date_str, cyc, available_fhrs).
    """
    session = requests.Session()
    session.headers["User-Agent"] = "EastAsiaSynopticCharts/1.1"

    resp = session.get(NOMADS_FILTER_URL, timeout=20)
    resp.raise_for_status()
    dates = sorted(set(re.findall(r"gfs\.(\d{8})", resp.text)), reverse=True)

    for date_str in dates[:3]:
        r_date = session.get(
            NOMADS_FILTER_URL,
            params={"dir": f"/gfs.{date_str}"},
            timeout=20,
        )
        if r_date.status_code != 200:
            continue
        cycles = sorted(
            set(re.findall(rf"gfs\.{date_str}%2F(\d{{2}})", r_date.text)),
            reverse=True,
        )
        for cyc in cycles:
            r_cyc = session.get(
                NOMADS_FILTER_URL,
                params={"dir": f"/gfs.{date_str}/{cyc}/atmos"},
                timeout=20,
            )
            if r_cyc.status_code != 200:
                continue
            avail = [
                fhr for fhr in FORECAST_HOURS
                if f"gfs.t{cyc}z.pgrb2full.0p50.f{fhr:03d}" in r_cyc.text
            ]
            if 0 in avail:
                print(
                    f"[GFS] Newest cycle with initial field: {date_str} {cyc}Z "
                    f"(available fhrs: {avail})"
                )
                return date_str, cyc, avail

    raise RuntimeError("Could not find any GFS 0.5° cycle with f000 on NOMADS.")


def download_gfs_grib(date_str: str, cyc: str, fhr: int, dest_path: Path):
    """Download filtered GRIB2 subset for one forecast hour."""
    filename = f"gfs.t{cyc}z.pgrb2full.0p50.f{fhr:03d}"
    params = {
        "file": filename,
        "dir": f"/gfs.{date_str}/{cyc}/atmos",
        "subregion": "",
        "leftlon": str(SUBREGION["leftlon"]),
        "rightlon": str(SUBREGION["rightlon"]),
        "toplat": str(SUBREGION["toplat"]),
        "bottomlat": str(SUBREGION["bottomlat"]),
        "lev_mean_sea_level": "on",
        "lev_surface": "on",
        "lev_2_m_above_ground": "on",
        "lev_10_m_above_ground": "on",
        "lev_1000_mb": "on",
        "lev_850_mb": "on",
        "lev_700_mb": "on",
        "lev_500_mb": "on",
        "lev_300_mb": "on",
        "var_PRMSL": "on",
        "var_PRATE": "on",
        "var_APCP": "on",
        "var_TMP": "on",
        "var_RH": "on",
        "var_UGRD": "on",
        "var_VGRD": "on",
        "var_HGT": "on",
        "var_VVEL": "on",
        "var_ABSV": "on",
    }
    resp = requests.get(NOMADS_FILTER_URL, params=params, timeout=60)
    resp.raise_for_status()
    if len(resp.content) < 5000:
        raise RuntimeError(f"GRIB download unexpectedly small ({len(resp.content)} bytes) for f{fhr:03d}")
    dest_path.write_bytes(resp.content)
    print(f"  Downloaded f{fhr:03d}: {len(resp.content) / 1024:.1f} KB")


def read_grib_fields(grib_path: Path):
    """Parse GRIB2 messages using eccodes into 2D numpy arrays (lat ascending S->N, lon ascending W->E)."""
    if eccodes is None:
        raise RuntimeError("eccodes Python package is required.")

    fields = {}
    lats = None
    lons = None

    with open(grib_path, "rb") as f:
        while True:
            gid = eccodes.codes_grib_new_from_file(f)
            if gid is None:
                break
            try:
                short_name = eccodes.codes_get(gid, "shortName")
                type_of_level = eccodes.codes_get(gid, "typeOfLevel")
                level = eccodes.codes_get(gid, "level")
                step_type = eccodes.codes_get(gid, "stepType")
                ni = eccodes.codes_get(gid, "Ni")
                nj = eccodes.codes_get(gid, "Nj")
                vals = eccodes.codes_get_values(gid).reshape(nj, ni)

                lat_first = eccodes.codes_get(gid, "latitudeOfFirstGridPointInDegrees")
                lat_last = eccodes.codes_get(gid, "latitudeOfLastGridPointInDegrees")
                flip_lat = lat_first > lat_last

                if lats is None:
                    lon_first = eccodes.codes_get(gid, "longitudeOfFirstGridPointInDegrees")
                    lon_last = eccodes.codes_get(gid, "longitudeOfLastGridPointInDegrees")
                    raw_lats = np.linspace(lat_first, lat_last, nj)
                    raw_lons = np.linspace(lon_first, lon_last, ni)
                    lats = raw_lats[::-1] if flip_lat else raw_lats
                    lons = raw_lons

                if flip_lat:
                    vals = vals[::-1, :]

                key = (short_name, type_of_level, int(level), step_type)
                fields[key] = vals.astype(np.float64)
            finally:
                eccodes.codes_release(gid)

    return lats, lons, fields


def pick_field(fields, short_names, level_types, level_val):
    if isinstance(short_names, str):
        short_names = [short_names]
    if isinstance(level_types, str):
        level_types = [level_types]
    for (sn, tol, lv, st), arr in fields.items():
        if sn in short_names and tol in level_types and lv == level_val:
            return arr
    return None


def compute_theta_e(temp_c: np.ndarray, rh_pct: np.ndarray, p_hpa: float = 850.0) -> np.ndarray:
    """Compute Equivalent Potential Temperature (K) using Bolton (1980)."""
    T = temp_c + 273.15
    rh = np.clip(rh_pct, 1.0, 100.0) / 100.0
    es = 6.112 * np.exp((17.67 * temp_c) / (temp_c + 243.5))
    e = np.clip(rh * es, 1e-4, p_hpa - 1.0)
    r = 0.622 * e / (p_hpa - e)
    t_lcl = 1.0 / (1.0 / (T - 55.0) - np.log(rh) / 2840.0) + 55.0
    theta_dl = T * ((1000.0 / (p_hpa - e)) ** 0.2854) * ((T / t_lcl) ** (0.28 * r))
    return theta_dl * np.exp(((3036.0 / t_lcl) - 1.78) * r * (1.0 + 0.448 * r))


def compute_vorticity_and_divergence(u: np.ndarray, v: np.ndarray, lats: np.ndarray, lons: np.ndarray):
    """Compute relative vorticity, absolute vorticity, and horizontal divergence in spherical coords (10^-5 s^-1)."""
    R = 6371000.0
    OMEGA = 7.292115e-5
    lat_rad = np.deg2rad(lats)[:, None]
    cos_lat = np.clip(np.cos(lat_rad), 0.05, 1.0)
    dlat = np.deg2rad(lats[1] - lats[0])
    dlon = np.deg2rad(lons[1] - lons[0])

    dv_dlon = np.gradient(v, dlon, axis=1)
    du_dlon = np.gradient(u, dlon, axis=1)
    du_cos_dlat = np.gradient(u * cos_lat, dlat, axis=0)
    dv_cos_dlat = np.gradient(v * cos_lat, dlat, axis=0)

    rel_vort = (dv_dlon - du_cos_dlat) / (R * cos_lat)
    f = 2.0 * OMEGA * np.sin(lat_rad)
    abs_vort = rel_vort + f
    div = (du_dlon + dv_cos_dlat) / (R * cos_lat)

    rel_vort = gaussian_filter(rel_vort * 1e5, sigma=1.0)
    abs_vort = gaussian_filter(abs_vort * 1e5, sigma=1.0)
    div = gaussian_filter(div * 1e5, sigma=1.2)
    return rel_vort, abs_vort, div


def detect_pressure_centers(mslp: np.ndarray, lats: np.ndarray, lons: np.ndarray):
    """Detect synoptic High (H) and Low (L) sea-level pressure centers across East Asia."""
    smooth = gaussian_filter(mslp, sigma=2.0)
    size = 13
    local_max = (smooth == maximum_filter(smooth, size=size))
    local_min = (smooth == minimum_filter(smooth, size=size))

    centers = []
    nlat, nlon = len(lats), len(lons)

    for j in range(5, nlat - 5):
        lat = float(lats[j])
        if not (5.0 <= lat <= 58.0):
            continue
        for i in range(5, nlon - 5):
            lon = float(lons[i])
            if not (72.0 <= lon <= 176.0):
                continue
            val = float(mslp[j, i])
            ring_mean = float(smooth[j - 6:j + 7, i - 6:i + 7].mean())
            is_tibet = (76.0 <= lon < 104.0 and 26.0 <= lat <= 39.5)

            if local_max[j, i] and val >= 1018.0 and (val - ring_mean >= 0.8):
                centers.append({
                    "type": "H",
                    "lat": round(lat, 2),
                    "lon": round(lon, 2),
                    "val": round(val, 1),
                    "prom": round(val - ring_mean, 2),
                })
            elif local_min[j, i] and (not is_tibet or val < 995.0):
                prom = ring_mean - val
                if (val <= 1018.0 and prom >= 0.8) or val <= 1008.0:
                    centers.append({
                        "type": "L",
                        "lat": round(lat, 2),
                        "lon": round(lon, 2),
                        "val": round(val, 1),
                        "prom": round(prom, 2),
                    })

    # De-duplicate nearby centers of same type (keep strongest/deepest within 6.5 deg)
    filtered = []
    centers.sort(key=lambda c: (-c["val"] if c["type"] == "H" else c["val"]))
    for c in centers:
        if not any(
            o["type"] == c["type"] and math.hypot(o["lat"] - c["lat"], o["lon"] - c["lon"]) < 6.5
            for o in filtered
        ):
            filtered.append({"type": c["type"], "lat": c["lat"], "lon": c["lon"], "val": c["val"]})
    return filtered[:18]


def _chaikin_smooth(pts, passes=2):
    """Smooth a 2D polyline using Chaikin corner-cutting while preserving endpoints."""
    cur = pts
    for _ in range(passes):
        if len(cur) < 3:
            break
        nxt = [cur[0]]
        for k in range(len(cur) - 1):
            p0, p1 = cur[k], cur[k + 1]
            nxt.append((0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1]))
            nxt.append((0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1]))
        nxt.append(cur[-1])
        cur = nxt
    return cur


def _resample_polyline(pts, step_deg=0.75):
    """Resample polyline to approximately uniform spacing in degrees."""
    if len(pts) < 2:
        return pts
    out = [pts[0]]
    acc = 0.0
    for k in range(1, len(pts)):
        x0, y0 = pts[k - 1]
        x1, y1 = pts[k]
        seg = math.hypot(x1 - x0, y1 - y0)
        if seg < 1e-6:
            continue
        while acc + seg >= step_deg:
            t = (step_deg - acc) / seg
            px = x0 + t * (x1 - x0)
            py = y0 + t * (y1 - y0)
            out.append((px, py))
            x0, y0 = px, py
            seg = math.hypot(x1 - x0, y1 - y0)
            acc = 0.0
        acc += seg
    if math.hypot(out[-1][0] - pts[-1][0], out[-1][1] - pts[-1][1]) > step_deg * 0.35:
        out.append(pts[-1])
    return out


def detect_fronts(thetae850: np.ndarray, u850: np.ndarray, v850: np.ndarray, mslp: np.ndarray, lats: np.ndarray, lons: np.ndarray):
    """Objective synoptic frontal analysis via Hewson (1998) Thermal Front Parameter (TFP) on 850 hPa theta-e.

    Returns list of fronts: [{"type": "cold"|"warm"|"stationary", "pts": [[lon, lat], ...], "warm_vec": [nx, ny]}].
    """
    nlat, nlon = len(lats), len(lons)
    dlat = float(lats[1] - lats[0])
    dlon = float(lons[1] - lons[0])

    te = gaussian_filter(thetae850, sigma=2.4)
    u_sm = gaussian_filter(u850, sigma=1.6)
    v_sm = gaussian_filter(v850, sigma=1.6)
    p_sm = gaussian_filter(mslp, sigma=2.0)

    R = 6371.0  # km
    lat_rad = np.deg2rad(lats)[:, None]
    cos_lat = np.clip(np.cos(lat_rad), 0.1, 1.0)
    dy = R * np.deg2rad(dlat)
    dx = R * np.deg2rad(dlon) * cos_lat

    dte_dy = np.gradient(te, dy, axis=0) * 100.0
    dte_dx = np.gradient(te, axis=1) / dx * 100.0
    gmag = np.hypot(dte_dx, dte_dy)

    # Unit vector pointing from COLD air toward WARM air (+grad theta_e)
    nx = dte_dx / (gmag + 1e-6)
    ny = dte_dy / (gmag + 1e-6)

    # TFP = -grad(|grad te|) . n_warm
    dg_dy = np.gradient(gmag, dy, axis=0) * 100.0
    dg_dx = np.gradient(gmag, axis=1) / dx * 100.0
    tfp = -(dg_dx * nx + dg_dy * ny)

    # Locator zero-crossing along TFP ridge
    dtfp_dy = np.gradient(tfp, dy, axis=0) * 100.0
    dtfp_dx = np.gradient(tfp, axis=1) / dx * 100.0
    loc = dtfp_dx * nx + dtfp_dy * ny

    dloc_dy = np.gradient(loc, dy, axis=0) * 100.0
    dloc_dx = np.gradient(loc, axis=1) / dx * 100.0
    d2tfp = dloc_dx * nx + dloc_dy * ny

    # Trough / cyclonic vorticity check
    d2p = np.gradient(np.gradient(p_sm, dy, axis=0), dy, axis=0) + np.gradient(np.gradient(p_sm, axis=1) / dx, axis=1) / dx
    vort850 = (np.gradient(v_sm, axis=1) / dx - np.gradient(u_sm * cos_lat, dy, axis=0) / cos_lat) * 1e2

    LON, LAT = np.meshgrid(lons, lats)
    tibet = (LON >= 72.0) & (LON < 105.5) & (LAT >= 25.0) & (LAT <= 41.5)
    in_dom = (LON >= 74.0) & (LON <= 176.0) & (LAT >= 8.0) & (LAT <= 56.0)
    mask = in_dom & (~tibet) & (gmag >= 3.0) & (tfp >= 0.45) & (d2tfp < 0) & ((vort850 > 0.2) | (d2p > 1e-5))

    segs = []
    for j in range(1, nlat - 2):
        for i in range(1, nlon - 2):
            if not (mask[j, i] or mask[j, i + 1] or mask[j + 1, i + 1] or mask[j + 1, i]):
                continue
            if 0.25 * (tfp[j, i] + tfp[j, i + 1] + tfp[j + 1, i + 1] + tfp[j + 1, i]) < 0.45:
                continue
            if 0.25 * (gmag[j, i] + gmag[j, i + 1] + gmag[j + 1, i + 1] + gmag[j + 1, i]) < 3.2:
                continue
            vals = [loc[j, i], loc[j, i + 1], loc[j + 1, i + 1], loc[j + 1, i]]
            code = (
                (1 if vals[0] >= 0 else 0)
                | (2 if vals[1] >= 0 else 0)
                | (4 if vals[2] >= 0 else 0)
                | (8 if vals[3] >= 0 else 0)
            )
            if code == 0 or code == 15:
                continue

            def interp(a, b):
                return 0.5 if abs(b - a) < 1e-9 else (-a) / (b - a)

            e0 = (i + interp(vals[0], vals[1]), j)
            e1 = (i + 1, j + interp(vals[1], vals[2]))
            e2 = (i + interp(vals[3], vals[2]), j + 1)
            e3 = (i, j + interp(vals[0], vals[3]))
            pairs = {
                1: [(e3, e0)], 14: [(e3, e0)], 2: [(e0, e1)], 13: [(e0, e1)],
                3: [(e3, e1)], 12: [(e3, e1)], 4: [(e1, e2)], 11: [(e1, e2)],
                6: [(e0, e2)], 9: [(e0, e2)], 7: [(e3, e2)], 8: [(e3, e2)],
                5: [(e3, e0), (e1, e2)], 10: [(e3, e2), (e0, e1)],
            }
            segs.extend(pairs.get(code, []))

    def kpt(p):
        return (round(p[0] * 50), round(p[1] * 50))

    adj = {}
    for idx_s, (a, b) in enumerate(segs):
        adj.setdefault(kpt(a), []).append(idx_s)
        adj.setdefault(kpt(b), []).append(idx_s)

    used = [False] * len(segs)
    raw_fronts = []
    for idx_s in range(len(segs)):
        if used[idx_s]:
            continue
        used[idx_s] = True
        chain = [segs[idx_s][0], segs[idx_s][1]]
        for fwd in (True, False):
            while True:
                end = chain[-1] if fwd else chain[0]
                nxt = -1
                for cand in adj.get(kpt(end), []):
                    if not used[cand]:
                        nxt = cand
                        break
                if nxt == -1:
                    break
                used[nxt] = True
                a, b = segs[nxt]
                pt = b if kpt(a) == kpt(end) else a
                if fwd:
                    chain.append(pt)
                else:
                    chain.insert(0, pt)

        geo_pts = [(float(lons[0] + gx * dlon), float(lats[0] + gy * dlat)) for gx, gy in chain]
        # Compute total polyline length in degrees (~111 km/deg)
        length_deg = sum(
            math.hypot(geo_pts[k][0] - geo_pts[k - 1][0], geo_pts[k][1] - geo_pts[k - 1][1])
            for k in range(1, len(geo_pts))
        )
        if length_deg < 4.5:  # Skip tiny <500 km noisy fragments
            continue

        # Classify front type via median cross-front normal wind vf = V850 . n_warm
        vfs, nxs, nys = [], [], []
        for gx, gy in chain:
            ii = min(nlon - 1, max(0, int(round(gx))))
            jj = min(nlat - 1, max(0, int(round(gy))))
            vfs.append(float(u_sm[jj, ii] * nx[jj, ii] + v_sm[jj, ii] * ny[jj, ii]))
            nxs.append(float(nx[jj, ii]))
            nys.append(float(ny[jj, ii]))

        med_vf = float(np.median(vfs))
        ftype = "cold" if med_vf > 1.8 else ("warm" if med_vf < -1.8 else "stationary")
        smooth_pts = _resample_polyline(_chaikin_smooth(geo_pts, passes=2), step_deg=0.8)
        raw_fronts.append({
            "type": ftype,
            "pts": [[round(p[0], 2), round(p[1], 2)] for p in smooth_pts],
            "warm_vec": [round(float(np.mean(nxs)), 3), round(float(np.mean(nys)), 3)],
        })

    # Merge nearby same-type front segments (within 2.6 deg) into smoother continuous fronts
    merged = True
    while merged and len(raw_fronts) > 1:
        merged = False
        for i in range(len(raw_fronts)):
            for j in range(i + 1, len(raw_fronts)):
                if raw_fronts[i]["type"] != raw_fronts[j]["type"]:
                    continue
                pi, pj = raw_fronts[i]["pts"], raw_fronts[j]["pts"]
                combos = [
                    (math.hypot(pi[-1][0] - pj[0][0], pi[-1][1] - pj[0][1]), pi + pj),
                    (math.hypot(pi[-1][0] - pj[-1][0], pi[-1][1] - pj[-1][1]), pi + list(reversed(pj))),
                    (math.hypot(pi[0][0] - pj[-1][0], pi[0][1] - pj[-1][1]), pj + pi),
                    (math.hypot(pi[0][0] - pj[0][0], pi[0][1] - pj[0][1]), list(reversed(pj)) + pi),
                ]
                best_d, best_pts = min(combos, key=lambda x: x[0])
                if best_d < 2.6:
                    wv = [
                        round(0.5 * (raw_fronts[i]["warm_vec"][0] + raw_fronts[j]["warm_vec"][0]), 3),
                        round(0.5 * (raw_fronts[i]["warm_vec"][1] + raw_fronts[j]["warm_vec"][1]), 3),
                    ]
                    raw_fronts[i] = {"type": raw_fronts[i]["type"], "pts": best_pts, "warm_vec": wv}
                    raw_fronts.pop(j)
                    merged = True
                    break
            if merged:
                break

    return raw_fronts


def encode_grid(arr: np.ndarray, scale: float, offset: float = 0.0) -> str:
    """Quantize 2D float array to Int16, delta-encode along rows, gzip, and base64-encode."""
    q = np.rint((arr - offset) / scale).astype(np.int32)
    q = np.clip(q, -32767, 32767).astype(np.int16)
    flat = q.ravel()
    deltas = np.empty_like(flat)
    deltas[0] = flat[0]
    deltas[1:] = np.subtract(flat[1:], flat[:-1], dtype=np.int16)
    compressed = gzip.compress(deltas.astype("<i2").tobytes(), compresslevel=9)
    return base64.b64encode(compressed).decode("ascii")


def process_forecast_hour(date_str: str, cyc: str, fhr: int, tmp_dir: Path):
    """Download, parse, and derive all fields for a single forecast hour."""
    grib_file = tmp_dir / f"gfs_{date_str}_{cyc}z_f{fhr:03d}.grib2"
    download_gfs_grib(date_str, cyc, fhr, grib_file)
    lats, lons, raw = read_grib_fields(grib_file)

    mslp = pick_field(raw, ["prmsl", "msl"], ["meanSea"], 0)
    if mslp is None:
        raise RuntimeError(f"PRMSL missing in f{fhr:03d}")
    mslp_hpa = mslp / 100.0

    t2m = pick_field(raw, ["2t", "t"], ["heightAboveGround"], 2)
    t2m_c = (t2m - 273.15) if t2m is not None else np.zeros_like(mslp_hpa)

    u10 = pick_field(raw, ["10u", "u"], ["heightAboveGround"], 10)
    v10 = pick_field(raw, ["10v", "v"], ["heightAboveGround"], 10)
    u10 = u10 if u10 is not None else np.zeros_like(mslp_hpa)
    v10 = v10 if v10 is not None else np.zeros_like(mslp_hpa)

    prate = pick_field(raw, ["prate"], ["surface"], 0)
    apcp = pick_field(raw, ["tp", "apcp"], ["surface"], 0)
    if prate is not None:
        precip_mmhr = np.maximum(prate * 3600.0, 0.0)
    elif apcp is not None:
        precip_mmhr = np.maximum(apcp / 6.0, 0.0)
    else:
        precip_mmhr = np.zeros_like(mslp_hpa)

    h1000 = pick_field(raw, ["gh", "z"], ["isobaricInhPa"], 1000)

    h850 = pick_field(raw, ["gh", "z"], ["isobaricInhPa"], 850)
    t850 = pick_field(raw, ["t"], ["isobaricInhPa"], 850) - 273.15
    rh850 = np.clip(pick_field(raw, ["r", "rh"], ["isobaricInhPa"], 850), 0.0, 100.0)
    u850 = pick_field(raw, ["u"], ["isobaricInhPa"], 850)
    v850 = pick_field(raw, ["v"], ["isobaricInhPa"], 850)
    thetae850 = compute_theta_e(t850, rh850, 850.0)

    h700 = pick_field(raw, ["gh", "z"], ["isobaricInhPa"], 700)
    t700 = pick_field(raw, ["t"], ["isobaricInhPa"], 700) - 273.15
    rh700 = np.clip(pick_field(raw, ["r", "rh"], ["isobaricInhPa"], 700), 0.0, 100.0)
    u700 = pick_field(raw, ["u"], ["isobaricInhPa"], 700)
    v700 = pick_field(raw, ["v"], ["isobaricInhPa"], 700)
    w700 = pick_field(raw, ["w", "vvel"], ["isobaricInhPa"], 700)
    w700 = gaussian_filter(w700, sigma=0.8) if w700 is not None else np.zeros_like(h700)

    h500 = pick_field(raw, ["gh", "z"], ["isobaricInhPa"], 500)
    t500 = pick_field(raw, ["t"], ["isobaricInhPa"], 500) - 273.15
    u500 = pick_field(raw, ["u"], ["isobaricInhPa"], 500)
    v500 = pick_field(raw, ["v"], ["isobaricInhPa"], 500)
    rel_vort500, abs_vort500, _ = compute_vorticity_and_divergence(u500, v500, lats, lons)

    thk500_1000 = (h500 - h1000) if h1000 is not None else np.full_like(h500, 5500.0)

    h300 = pick_field(raw, ["gh", "z"], ["isobaricInhPa"], 300)
    t300 = pick_field(raw, ["t"], ["isobaricInhPa"], 300) - 273.15
    u300 = pick_field(raw, ["u"], ["isobaricInhPa"], 300)
    v300 = pick_field(raw, ["v"], ["isobaricInhPa"], 300)
    _, _, div300 = compute_vorticity_and_divergence(u300, v300, lats, lons)

    centers = detect_pressure_centers(mslp_hpa, lats, lons)
    fronts = detect_fronts(thetae850, u850, v850, mslp_hpa, lats, lons)

    init_dt = datetime.strptime(f"{date_str}{cyc}", "%Y%m%d%H").replace(tzinfo=timezone.utc)
    valid_dt = init_dt + timedelta(hours=fhr)
    valid_taipei = valid_dt + timedelta(hours=8)

    encoded = {
        "mslp": encode_grid(mslp_hpa, 0.1, 1000.0),
        "t2m": encode_grid(t2m_c, 0.1, 0.0),
        "u10": encode_grid(u10, 0.1, 0.0),
        "v10": encode_grid(v10, 0.1, 0.0),
        "precip": encode_grid(precip_mmhr, 0.05, 0.0),
        "thk": encode_grid(thk500_1000, 1.0, 5000.0),
        "h850": encode_grid(h850, 1.0, 1400.0),
        "t850": encode_grid(t850, 0.1, 0.0),
        "rh850": encode_grid(rh850, 0.5, 0.0),
        "te850": encode_grid(thetae850, 0.1, 300.0),
        "u850": encode_grid(u850, 0.1, 0.0),
        "v850": encode_grid(v850, 0.1, 0.0),
        "h700": encode_grid(h700, 1.0, 3000.0),
        "t700": encode_grid(t700, 0.1, 0.0),
        "rh700": encode_grid(rh700, 0.5, 0.0),
        "w700": encode_grid(w700, 0.01, 0.0),
        "u700": encode_grid(u700, 0.1, 0.0),
        "v700": encode_grid(v700, 0.1, 0.0),
        "h500": encode_grid(h500, 1.0, 5500.0),
        "t500": encode_grid(t500, 0.1, 0.0),
        "vort500": encode_grid(rel_vort500, 0.1, 0.0),
        "avort500": encode_grid(abs_vort500, 0.1, 0.0),
        "u500": encode_grid(u500, 0.1, 0.0),
        "v500": encode_grid(v500, 0.1, 0.0),
        "h300": encode_grid(h300, 1.0, 9000.0),
        "t300": encode_grid(t300, 0.1, 0.0),
        "div300": encode_grid(div300, 0.1, 0.0),
        "u300": encode_grid(u300, 0.1, 0.0),
        "v300": encode_grid(v300, 0.1, 0.0),
    }

    return lats, lons, {
        "fhr": fhr,
        "valid_utc": valid_dt.strftime("%Y-%m-%d %H:%MZ"),
        "valid_cst": valid_taipei.strftime("%Y-%m-%d %H:%M CST"),
        "centers": centers,
        "fronts": fronts,
        "fields": encoded,
    }


def _clip_and_simplify_ring(coords, lon_min=50.0, lon_max=190.0, lat_min=-5.0, lat_max=72.0, tol=0.07):
    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    if max(xs) < lon_min or min(xs) > lon_max or max(ys) < lat_min or min(ys) > lat_max:
        return None
    out = []
    last = None
    for x, y in coords:
        cx = round(max(lon_min - 5, min(lon_max + 5, x)), 2)
        cy = round(max(lat_min - 5, min(lat_max + 5, y)), 2)
        if last is None or abs(cx - last[0]) >= tol or abs(cy - last[1]) >= tol:
            out.append([cx, cy])
            last = (cx, cy)
    return out if len(out) >= 2 else None


def fetch_east_asia_geo():
    geo_cache = DATA_DIR / "east_asia_geo.json"
    if geo_cache.exists():
        return json.loads(geo_cache.read_text(encoding="utf-8"))

    print("[GEO] Downloading Natural Earth 50m land & country borders...")
    land_gj = requests.get(NE_LAND_URL, timeout=30).json()
    borders_gj = requests.get(NE_BORDERS_URL, timeout=30).json()

    land_polys = []
    for feat in land_gj.get("features", []):
        geom = feat.get("geometry", {})
        gtype = geom.get("type")
        polys = [geom["coordinates"]] if gtype == "Polygon" else (geom["coordinates"] if gtype == "MultiPolygon" else [])
        for poly in polys:
            if not poly:
                continue
            outer = _clip_and_simplify_ring(poly[0], tol=0.07)
            if outer and len(outer) >= 4:
                land_polys.append(outer)

    border_lines = []
    for feat in borders_gj.get("features", []):
        geom = feat.get("geometry", {})
        gtype = geom.get("type")
        lines = [geom["coordinates"]] if gtype == "LineString" else (geom["coordinates"] if gtype == "MultiLineString" else [])
        for line in lines:
            cl = _clip_and_simplify_ring(line, tol=0.07)
            if cl and len(cl) >= 2:
                border_lines.append(cl)

    geo = {
        "land": land_polys,
        "borders": border_lines,
        "cities": [
            {"name": "台北", "en": "Taipei", "lat": 25.03, "lon": 121.56, "primary": True},
            {"name": "高雄", "en": "Kaohsiung", "lat": 22.63, "lon": 120.30, "primary": False},
            {"name": "東京", "en": "Tokyo", "lat": 35.68, "lon": 139.69, "primary": True},
            {"name": "首爾", "en": "Seoul", "lat": 37.57, "lon": 126.98, "primary": True},
            {"name": "北京", "en": "Beijing", "lat": 39.90, "lon": 116.41, "primary": True},
            {"name": "上海", "en": "Shanghai", "lat": 31.23, "lon": 121.47, "primary": True},
            {"name": "香港", "en": "Hong Kong", "lat": 22.32, "lon": 114.17, "primary": True},
            {"name": "馬尼拉", "en": "Manila", "lat": 14.60, "lon": 120.98, "primary": True},
            {"name": "沖繩", "en": "Naha", "lat": 26.21, "lon": 127.68, "primary": False},
            {"name": "札幌", "en": "Sapporo", "lat": 43.06, "lon": 141.35, "primary": False},
            {"name": "海參崴", "en": "Vladivostok", "lat": 43.12, "lon": 131.89, "primary": False},
            {"name": "成都", "en": "Chengdu", "lat": 30.57, "lon": 104.07, "primary": False},
            {"name": "胡志明", "en": "Ho Chi Minh", "lat": 10.82, "lon": 106.63, "primary": False},
        ],
    }

    geo_cache.write_text(json.dumps(geo, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return geo


def fetch_latest_if_needed(force: bool = False):
    """Check NOMADS for a newer GFS cycle (or more fhrs of the newest cycle) and update gfs_east_asia.json.

    Returns (updated: bool, meta: dict).
    """
    date_str, cyc, avail_fhrs = probe_latest_gfs_cycle()
    run_id = f"{date_str}_{cyc}Z"
    out_path = DATA_DIR / "gfs_east_asia.json"

    if not force and out_path.exists():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
            ex_meta = existing.get("meta", {})
            ex_run = f"{ex_meta.get('run_date', '')}_{ex_meta.get('cycle', '')}"
            ex_fhrs = [s["fhr"] for s in existing.get("steps", [])]
            if ex_run == run_id and ex_fhrs == avail_fhrs:
                print(f"[GFS] Already up to date: {run_id} ({len(avail_fhrs)} steps)")
                return False, ex_meta
        except Exception:
            pass

    fetch_east_asia_geo()

    steps = []
    lats = lons = None
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for fhr in avail_fhrs:
            lats, lons, step_data = process_forecast_hour(date_str, cyc, fhr, tmp_dir)
            steps.append(step_data)

    init_dt = datetime.strptime(f"{date_str}{cyc}", "%Y%m%d%H").replace(tzinfo=timezone.utc)
    init_cst = init_dt + timedelta(hours=8)
    fetched_cst = datetime.now(timezone.utc) + timedelta(hours=8)

    dataset = {
        "meta": {
            "model": "NOAA GFS 0.5°",
            "run_id": run_id,
            "run_date": date_str,
            "cycle": f"{cyc}Z",
            "init_utc": init_dt.strftime("%Y-%m-%d %H:%MZ"),
            "init_cst": init_cst.strftime("%Y-%m-%d %H:%M CST"),
            "fetched_cst": fetched_cst.strftime("%Y-%m-%d %H:%M CST"),
            "complete": len(avail_fhrs) == len(FORECAST_HOURS),
            "domain": PLOT_DOMAIN,
            "nlat": int(len(lats)),
            "nlon": int(len(lons)),
            "lat0": float(lats[0]),
            "lat1": float(lats[-1]),
            "dlat": float(lats[1] - lats[0]),
            "lon0": float(lons[0]),
            "lon1": float(lons[-1]),
            "dlon": float(lons[1] - lons[0]),
            "scales": {
                "mslp": [0.1, 1000.0],
                "t2m": [0.1, 0.0],
                "u10": [0.1, 0.0],
                "v10": [0.1, 0.0],
                "precip": [0.05, 0.0],
                "thk": [1.0, 5000.0],
                "h850": [1.0, 1400.0],
                "t850": [0.1, 0.0],
                "rh850": [0.5, 0.0],
                "te850": [0.1, 300.0],
                "u850": [0.1, 0.0],
                "v850": [0.1, 0.0],
                "h700": [1.0, 3000.0],
                "t700": [0.1, 0.0],
                "rh700": [0.5, 0.0],
                "w700": [0.01, 0.0],
                "u700": [0.1, 0.0],
                "v700": [0.1, 0.0],
                "h500": [1.0, 5500.0],
                "t500": [0.1, 0.0],
                "vort500": [0.1, 0.0],
                "avort500": [0.1, 0.0],
                "u500": [0.1, 0.0],
                "v500": [0.1, 0.0],
                "h300": [1.0, 9000.0],
                "t300": [0.1, 0.0],
                "div300": [0.1, 0.0],
                "u300": [0.1, 0.0],
                "v300": [0.1, 0.0],
            },
        },
        "steps": steps,
    }

    # Atomic write so live HTTP readers never see partial JSON
    tmp_out = out_path.with_suffix(".json.tmp")
    tmp_out.write_text(json.dumps(dataset, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    tmp_out.replace(out_path)
    print(f"[DONE] Updated {out_path} to {run_id} ({out_path.stat().st_size / 1024:.1f} KB, {len(steps)} steps)")
    return True, dataset["meta"]


if __name__ == "__main__":
    import sys
    fetch_latest_if_needed(force="--force" in sys.argv)
