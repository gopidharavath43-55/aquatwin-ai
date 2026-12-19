"""
AquaTwin AI — Live 1-Minute All-India Google Earth Engine (GEE) Sync Engine
Continuously queries Google Earth Engine every 60 seconds across all 36 Indian
States & UTs (28 States + 8 UTs) and all 790 Districts using India land-masked
Sentinel-2 optics, JRC GSW fill %, NASA GPM IMERG, NASA SMAP, and NOAA GFS.
"""

from __future__ import annotations

import csv
import json
import logging
import math
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import ee

from ml.gee_water_engine import (
    DISTRICT_RES_COORDS_OVERRIDE,
    INDIA_STATES_33,
    STATE_RES_COORDS_OVERRIDE,
    build_inland_mask,
    build_water_masked_s2_image,
    compute_fill_pct,
    compute_surface_water_ratio,
    score_real_water_quantity,
)

def _load_all33_district_meta() -> tuple[dict[str, list[tuple]], list[tuple]]:
    cat_path = Path(__file__).resolve().parent.parent / "ml" / "all_india_districts_catalog.json"
    if cat_path.exists():
        try:
            raw = json.loads(cat_path.read_text(encoding="utf-8")).get("by_state") or {}
            by_st = {st: [tuple(r) for r in items] for st, items in raw.items() if items}
            flat = [rec for items in by_st.values() for rec in items]
            if by_st and flat:
                return by_st, flat
        except Exception as exc:
            logger.warning("Could not load catalog JSON %s: %s", cat_path, exc)
    try:
        from ml.collect_state_districts_gee_10y import STATE_DISTRICTS_META as _m, ALL_DISTRICT_TUPLES as _a
        return _m, _a
    except Exception:
        return {}, []

logger = logging.getLogger("aquatwin.gee_live")
STATE_DISTRICTS_META, ALL_DISTRICT_TUPLES = _load_all33_district_meta()

IST = timezone(timedelta(hours=5, minutes=30))
ROOT_DIR = Path(__file__).resolve().parent.parent
PROJECT_FILE = ROOT_DIR / "ml" / "gee_project.txt"
PRED_FILE = ROOT_DIR / "ml" / "ml_predictions.json"
DIST_FILE = ROOT_DIR / "ml" / "state_districts.json"
LIVE_CACHE_DIR = ROOT_DIR / "backend" / "live_cache"
CSV_TARGETS = [
    LIVE_CACHE_DIR / "india_water_data.csv",
    ROOT_DIR / "backend" / "india_water_data.csv",
]

SYNC_INTERVAL_SEC = 60

_lock = threading.RLock()
_sync_cond = threading.Condition(_lock)
_ee_ready = False
_worker_started = False
_stop_event = threading.Event()

_live_payload: dict[str, Any] = {
    "ok": True,
    "source": "Initializing Google Earth Engine...",
    "interval_sec": SYNC_INTERVAL_SEC,
    "sync_count": 0,
    "syncing": False,
    "last_sync_ist": None,
    "last_sync_epoch_ms": 0,
    "sync_duration_sec": 0.0,
    "datasets": {
        "sentinel2_latest_utc": None,
        "gpm_imerg_latest_utc": None,
        "noaa_gfs_latest_utc": None,
        "inland_mask": "USDOS/LSIB_SIMPLE/2017 (-1.2km inland, zero sea)",
    },
    "states": [],
    "districts_by_state": {},
    "district_counts": {},
    "error": None,
}


def _read_gee_project() -> str:
    if PROJECT_FILE.exists():
        return PROJECT_FILE.read_text(encoding="utf-8-sig").strip()
    return "telangana-515614"


def _ensure_ee() -> str:
    global _ee_ready
    proj = _read_gee_project()
    if not _ee_ready:
        if proj:
            ee.Initialize(project=proj)
        else:
            ee.Initialize()
        _ee_ready = True
    return proj


def _score_water(
    turb: float = 0.72,
    ndci: float = -0.05,
    res_pct: float = 55.0,
    poll_idx: float = 42.0,
    gw_ext: float = 48.0,
    water_pct: float = 3.5,
    jrc_max_pct: float = 0.0,
    ndwi_mean: float = 0.0,
    gw_depth: float = 8.0,
    spi_6m: float = 0.0,
    rain_dep: float = 0.0,
) -> tuple[str, float, str, str]:
    status, qty, risk, rec = score_real_water_quantity(
        fill_pct=res_pct,
        water_pct=water_pct,
        jrc_max_pct=jrc_max_pct,
        ndwi_mean=ndwi_mean,
        gw_ext=gw_ext,
        gw_depth=gw_depth,
        spi_6m=spi_6m,
        rain_dep=rain_dep,
    )
    return status, qty, risk, rec


def _load_baseline_map() -> dict[str, dict[str, Any]]:
    base: dict[str, dict[str, Any]] = {}
    if PRED_FILE.exists():
        try:
            bundle = json.loads(PRED_FILE.read_text(encoding="utf-8"))
            for item in (bundle.get("states") or bundle.get("districts") or []):
                st = str(item.get("state") or item.get("district") or "").strip()
                if st:
                    base[st] = dict(item)
        except Exception as exc:
            logger.warning("Could not load baseline ml_predictions.json: %s", exc)
    return base


def _load_baseline_districts_map() -> dict[str, dict[str, Any]]:
    base: dict[str, dict[str, Any]] = {}
    if DIST_FILE.exists():
        try:
            bundle = json.loads(DIST_FILE.read_text(encoding="utf-8"))
            by_st = bundle.get("by_state") or {}
            for st_name, items in by_st.items():
                for item in (items or []):
                    dist_name = str(item.get("district") or "").strip()
                    if dist_name:
                        base[f"{st_name}|{dist_name}"] = dict(item)
        except Exception as exc:
            logger.warning("Could not load baseline state_districts.json: %s", exc)
    return base


def _build_seed_row(meta: tuple, b: dict[str, Any], is_district: bool = False) -> dict[str, Any]:
    name, kind_or_parent, basin, region, lat, lng, res_lat, res_lng, res_name, cap_tmc, norm_rain, gw_b, gw_ext_b, urb = meta
    if is_district:
        res_lat, res_lng = DISTRICT_RES_COORDS_OVERRIDE.get((kind_or_parent, name), (res_lat, res_lng))
    ndwi = float(b.get("ndwi_mean", 0.08))
    turb = float(b.get("turbidity_index", 0.88))
    water = float(b.get("water_coverage_pct", 3.5))
    ndci = float(b.get("ndci_water", -0.06))
    res_pct = float(b.get("res_storage_pct", 55.0))
    gw_ext = float(b.get("gw_extraction_pct", gw_ext_b))
    poll = float(b.get("pollution_idx", 35.0 + urb * 22.0))
    status, wqi_calc, risk, rec = _score_water(turb, ndci, res_pct, poll, gw_ext)
    wqi = float(b.get("xgb_wqi", wqi_calc))
    parent_state = kind_or_parent if is_district else name
    b_light = {k: v for k, v in b.items() if k != "annual_10y"}

    return {
        **b_light,
        "state": parent_state,
        "parent_state": parent_state if is_district else None,
        "district": name,
        "state_type": "District" if is_district else kind_or_parent,
        "region": region,
        "river_basin": b.get("river_basin", basin),
        "reservoir_name": b.get("reservoir_name", res_name),
        "latitude": lat,
        "longitude": lng,
        "res_lat": res_lat,
        "res_lng": res_lng,
        "ndwi_mean": ndwi,
        "ndmi_proxy": float(b.get("ndmi_proxy", 0.14)),
        "ndci_water": ndci,
        "turbidity_index": turb,
        "water_coverage_pct": water,
        "res_storage_pct": res_pct,
        "pollution_idx": poll,
        "status": status,
        "wqi_score": round(wqi, 1),
        "xgb_wqi": round(wqi, 1),
        "risk_level": risk,
        "ai_recommendation": rec,
        "last_satellite_sync": b.get("last_satellite_sync", "Seeded Baseline"),
    }


def _seed_initial_payload() -> None:
    base = _load_baseline_map()
    dist_base = _load_baseline_districts_map()
    rows = [_build_seed_row(meta, base.get(meta[0], {}), is_district=False) for meta in INDIA_STATES_33]
    by_state: dict[str, list[dict[str, Any]]] = {}
    for st_name, d_metas in STATE_DISTRICTS_META.items():
        by_state[st_name] = [
            _build_seed_row(dm, dist_base.get(f"{st_name}|{dm[0]}", {}), is_district=True)
            for dm in d_metas
        ]
    with _lock:
        if not _live_payload["states"]:
            _live_payload["states"] = rows
            if rows:
                _live_payload["last_sync_ist"] = rows[0].get("last_satellite_sync")
        if not _live_payload["districts_by_state"] and by_state:
            _live_payload["districts_by_state"] = by_state
            _live_payload["district_counts"] = {k: len(v) for k, v in by_state.items()}


def _persist_csv(rows: list[dict[str, Any]], extra_targets: list[Path] | None = None) -> None:
    if not rows:
        return
    cols = [
        "state", "district", "state_type", "region", "latitude", "longitude",
        "ndwi_mean", "ndmi_proxy", "turbidity_index", "water_coverage_pct",
        "rainfall_mm", "temp_c", "gw_depth_mbgl", "gw_extraction_pct",
        "reservoir_name", "res_storage_pct", "wqi_score", "last_satellite_sync",
    ]
    for path in (extra_targets if extra_targets is not None else CSV_TARGETS):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                for r in rows:
                    w.writerow({c: r.get(c, "") for c in cols})
        except Exception as exc:
            logger.warning("Failed writing CSV %s: %s", path, exc)


def _build_synced_row(
    key: str,
    meta: tuple,
    b: dict[str, Any],
    s2_map: dict[str, Any],
    gpm_map: dict[str, Any],
    smap_map: dict[str, Any],
    gfs_map: dict[str, Any],
    sync_stamp_ist: str,
    s2_utc: str | None,
    gpm_utc: str | None,
    gfs_utc: str | None,
    is_district: bool = False,
) -> dict[str, Any]:
    name, kind_or_parent, basin, region, lat, lng, res_lat, res_lng, res_name, cap_tmc, norm_rain, gw_b, gw_ext_b, urb = meta
    if is_district:
        res_lat, res_lng = DISTRICT_RES_COORDS_OVERRIDE.get((kind_or_parent, name), (res_lat, res_lng))
    s2_p = s2_map.get(key, {})
    gpm_p = gpm_map.get(key, {})
    smap_p = smap_map.get(key, {})
    gfs_p = gfs_map.get(key, {})

    raw_ndwi = s2_p.get("ndwi_mean")
    raw_ndmi = s2_p.get("ndmi_proxy")
    raw_turb = s2_p.get("turbidity_index")
    raw_ndci = s2_p.get("ndci_water")
    raw_wpct = s2_p.get("water_coverage_pct")
    raw_jrc = s2_p.get("jrc_max_pct")

    ndwi_val = float(raw_ndwi) if raw_ndwi is not None and math.isfinite(float(raw_ndwi)) else float(b.get("ndwi_mean", 0.08))
    ndmi_val = float(raw_ndmi) if raw_ndmi is not None and math.isfinite(float(raw_ndmi)) else float(b.get("ndmi_proxy", 0.14))
    turb_raw = float(raw_turb) if raw_turb is not None and math.isfinite(float(raw_turb)) else float(b.get("turbidity_index", 0.88))
    ndci_raw = float(raw_ndci) if raw_ndci is not None and math.isfinite(float(raw_ndci)) else float(b.get("ndci_water", -0.06))
    wpct_raw = float(raw_wpct) if raw_wpct is not None and math.isfinite(float(raw_wpct)) else float(b.get("water_coverage_pct", 3.5))
    jrc_raw = float(raw_jrc) if raw_jrc is not None and math.isfinite(float(raw_jrc)) else float(b.get("jrc_max_pct", 0.0))

    ndwi_val = round(max(-0.85, min(0.85, ndwi_val)), 4)
    ndmi_val = round(max(-0.45, min(0.75, ndmi_val)), 4)
    turb_val = round(max(0.30, min(1.85, turb_raw)), 4)
    ndci_val = round(max(-0.45, min(0.55, ndci_raw)), 4)
    water_val = round(max(0.0, min(100.0, wpct_raw)), 4)
    jrc_val = round(max(0.0, min(100.0, jrc_raw)), 2)

    gpm_24 = gpm_p.get("gpm_rain_24h_mm")
    gpm_30 = gpm_p.get("gpm_rain_30d_mm")
    rain_live_24h = round(max(0.0, float(gpm_24)), 2) if gpm_24 is not None and math.isfinite(float(gpm_24)) else 0.0
    rain_30d = round(max(0.0, float(gpm_30)), 1) if gpm_30 is not None and math.isfinite(float(gpm_30)) else float(b.get("rainfall_mm", rain_live_24h * 30.0))

    sm_raw = smap_p.get("sm_rootzone", smap_p.get("mean"))
    sm_rz = float(sm_raw) if sm_raw is not None and math.isfinite(float(sm_raw)) else 0.24

    gfs_t = gfs_p.get("temperature_2m_above_ground")
    temp_c = round(float(gfs_t), 1) if gfs_t is not None and math.isfinite(float(gfs_t)) else float(b.get("temp_c", 24.0))

    gfs_rh = gfs_p.get("relative_humidity_2m_above_ground")
    humidity_pct = round(max(5.0, min(100.0, float(gfs_rh))), 1) if gfs_rh is not None and math.isfinite(float(gfs_rh)) else float(b.get("humidity_pct", 55.0))

    gfs_pwat = gfs_p.get("precipitable_water_entire_atmosphere")
    pwat_mm = round(max(0.0, float(gfs_pwat)), 1) if gfs_pwat is not None and math.isfinite(float(gfs_pwat)) else 20.0

    base_res = float(b.get("res_storage_pct", 55.0))
    res_pct = compute_fill_pct(water_val, jrc_val, base_res)
    res_sto = round(cap_tmc * (res_pct / 100.0), 2)
    res_status = "Surplus" if res_pct >= 80 else ("Normal" if res_pct >= 45 else "Low Storage")

    base_gw = float(b.get("gw_depth_mbgl", gw_b))
    gw_depth = round(max(1.2, min(26.0, base_gw + (0.25 - sm_rz) * 2.2)), 2)

    base_ext = float(b.get("gw_extraction_pct", gw_ext_b))
    gw_ext_val = round(max(1.0, min(175.0, base_ext + (0.24 - sm_rz) * 14.0)), 1)
    gw_stat = (
        "Over-Exploited" if (gw_ext_val >= 100.0 or (gw_ext_val >= 90.0 and gw_depth >= 14.0))
        else ("Critical" if (gw_ext_val >= 90.0 or (gw_ext_val >= 78.0 and gw_depth >= 13.0))
              else ("Semi-Critical" if gw_ext_val >= 70.0 else "Safe"))
    )
    poll_idx = float(b.get("pollution_idx", round(24.0 + urb * 32.0 + max(0.0, turb_val - 0.75) * 18.0, 2)))
    spi_6m = float(b.get("spi_6m_proxy", 0.0))
    rain_dep = float(b.get("rain_departure_pct", 0.0))
    surf_pct = compute_surface_water_ratio(water_val, jrc_val, ndwi_val, res_pct)
    status, qty_val, risk, rec = _score_water(
        turb_val,
        ndci_val,
        res_pct,
        poll_idx,
        gw_ext_val,
        water_pct=water_val,
        jrc_max_pct=jrc_val,
        ndwi_mean=ndwi_val,
        gw_depth=gw_depth,
        spi_6m=spi_6m,
        rain_dep=rain_dep,
    )
    water_deficit = round(max(0.0, 100.0 - qty_val), 1)
    hydro_stress = round(
        max(0.0, min(100.0,
            (100.0 - res_pct) * 0.40
            + (min(120.0, gw_ext_val) / 1.2) * 0.35
            + max(0.0, min(3.0, -spi_6m)) * 10.0 * 0.25
        )),
        1,
    )
    parent_state = kind_or_parent if is_district else name
    b_light = {k: v for k, v in b.items() if k != "annual_10y"}

    return {
        **b_light,
        "state": parent_state,
        "parent_state": parent_state if is_district else None,
        "district": name,
        "state_type": "District" if is_district else kind_or_parent,
        "region": region,
        "latitude": lat,
        "longitude": lng,
        "res_lat": res_lat,
        "res_lng": res_lng,
        "river_basin": b.get("river_basin", basin),
        "reservoir_name": res_name if is_district else b.get("reservoir_name", res_name),
        "ndwi_mean": ndwi_val,
        "ndmi_proxy": ndmi_val,
        "ndci_water": ndci_val,
        "turbidity_index": turb_val,
        "water_coverage_pct": water_val,
        "jrc_max_pct": jrc_val,
        "surface_water_pct": surf_pct,
        "rainfall_mm": rain_30d,
        "rain_live_24h_mm": rain_live_24h,
        "sm_rootzone": round(sm_rz, 4),
        "temp_c": temp_c,
        "humidity_pct": humidity_pct,
        "precipitable_water_mm": pwat_mm,
        "pollution_idx": round(poll_idx, 2),
        "gw_depth_mbgl": gw_depth,
        "gw_extraction_pct": gw_ext_val,
        "gw_status": gw_stat,
        "hydro_stress_index": hydro_stress,
        "res_storage_pct": res_pct,
        "reservoir_idx": res_pct,
        "res_storage_tmc": res_sto,
        "res_status": res_status,
        "status": status,
        "water_quantity_idx": qty_val,
        "qty_score": qty_val,
        "water_deficit_pct": water_deficit,
        "wqi_score": qty_val,
        "xgb_wqi": qty_val,
        "risk_level": risk,
        "ai_recommendation": rec,
        "last_satellite_sync": sync_stamp_ist,
        "gee_s2_latest_utc": s2_utc,
        "gee_gpm_latest_utc": gpm_utc,
        "gee_gfs_latest_utc": gfs_utc,
    }


_ee_cooldown_until = 0.0


def _open_meteo_fallback_sync(baseline: dict[str, dict[str, Any]], dist_baseline: dict[str, dict[str, Any]], proj: str) -> dict[str, Any] | None:
    """Polite Open-Meteo + baseline telemetry fallback whenever GEE quota/concurrency enters cooldown."""
    t0 = time.time()
    try:
        lats = ",".join(f"{float(m[4]):.4f}" for m in INDIA_STATES_33)
        lons = ",".join(f"{float(m[5]):.4f}" for m in INDIA_STATES_33)
        url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={lats}&longitude={lons}"
            "&current=temperature_2m,relative_humidity_2m,precipitation&timezone=Asia%2FKolkata"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "AquaTwin-LiveSync/1.169"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            arr = json.loads(resp.read().decode("utf-8"))
        if not isinstance(arr, list) or len(arr) != len(INDIA_STATES_33):
            return None

        gfs_map: dict[str, dict[str, Any]] = {}
        gpm_map: dict[str, dict[str, Any]] = {}
        for meta, entry in zip(INDIA_STATES_33, arr):
            cur = (entry or {}).get("current") or {}
            t_c = cur.get("temperature_2m")
            rh = cur.get("relative_humidity_2m")
            pr = float(cur.get("precipitation") or 0.0)
            st_key = f"S|{meta[0]}"
            gfs_map[st_key] = {
                "temperature_2m_above_ground": t_c,
                "relative_humidity_2m_above_ground": rh,
            }
            if pr > 0:
                gpm_map[st_key] = {"gpm_rain_24h_mm": pr}
            for dm in STATE_DISTRICTS_META.get(meta[0], []):
                d_key = f"D|{meta[0]}|{dm[0]}"
                gfs_map[d_key] = gfs_map[st_key]
                if pr > 0:
                    gpm_map[d_key] = gpm_map[st_key]

        now_ist = datetime.now(IST)
        sync_stamp_ist = now_ist.strftime("%Y-%m-%d %H:%M:%S IST")
        rows = [
            _build_synced_row(
                f"S|{meta[0]}", meta, baseline.get(meta[0], {}),
                {}, gpm_map, gpm_map, gfs_map, sync_stamp_ist, None, None, sync_stamp_ist, is_district=False,
            )
            for meta in INDIA_STATES_33
        ]
        by_state: dict[str, list[dict[str, Any]]] = {}
        all_dist_rows: list[dict[str, Any]] = []
        for st_name, d_metas in STATE_DISTRICTS_META.items():
            d_rows = [
                _build_synced_row(
                    f"D|{st_name}|{dm[0]}", dm, dist_baseline.get(f"{st_name}|{dm[0]}", {}),
                    {}, gpm_map, gpm_map, gfs_map, sync_stamp_ist, None, None, sync_stamp_ist, is_district=True,
                )
                for dm in d_metas
            ]
            by_state[st_name] = d_rows
            all_dist_rows.extend(d_rows)
        dur = round(time.time() - t0, 2)
        with _lock:
            _live_payload["source"] = f"Open-Meteo + {proj} Cached Satellite Baseline 1-Min Sync"
            _live_payload["sync_count"] = int(_live_payload.get("sync_count", 0)) + 1
            _live_payload["syncing"] = False
            _live_payload["last_sync_ist"] = sync_stamp_ist
            _live_payload["last_sync_epoch_ms"] = int(time.time() * 1000)
            _live_payload["sync_duration_sec"] = dur
            _live_payload["states"] = rows
            _live_payload["districts_by_state"] = by_state
            _live_payload["district_counts"] = {k: len(v) for k, v in by_state.items()}
            _live_payload["error"] = None
            _sync_cond.notify_all()
        logger.info("[LIVE-FALLBACK-1M] Synced %d States & UTs + %d Districts via Open-Meteo in %.2fs", len(rows), len(all_dist_rows), dur)
        return get_live_snapshot()
    except Exception as fb_exc:
        logger.warning("Open-Meteo fallback sync warning: %s", fb_exc)
        return None


def sync_live_gee_once() -> dict[str, Any]:
    """Fetch fresh real-time sea-free Sentinel-2 + JRC + GPM + SMAP + NOAA GFS across 36 States & 790 Districts."""
    global _ee_cooldown_until
    t0 = time.time()
    proj = _ensure_ee()
    baseline = _load_baseline_map()
    dist_baseline = _load_baseline_districts_map()

    with _lock:
        _live_payload["syncing"] = True

    if time.time() < _ee_cooldown_until:
        fb = _open_meteo_fallback_sync(baseline, dist_baseline, proj)
        if fb is not None:
            return fb

    try:
        end_utc = datetime.now(timezone.utc)
        end_str = (end_utc + timedelta(days=1)).strftime("%Y-%m-%d")
        s2_start_str = (end_utc - timedelta(days=60)).strftime("%Y-%m-%d")
        gpm_start_str = (end_utc - timedelta(days=30)).strftime("%Y-%m-%d")
        gpm_24h_start_str = (end_utc - timedelta(days=2)).strftime("%Y-%m-%d")
        smap_start_str = (end_utc - timedelta(days=12)).strftime("%Y-%m-%d")
        gfs_start_str = (end_utc - timedelta(days=5)).strftime("%Y-%m-%d")

        def _dist_buf_m(st_label: str) -> int:
            if st_label in ("Telangana", "Andhra Pradesh"):
                return 5500
            if st_label in ("Lakshadweep", "Puducherry"):
                return 6500
            return 14000

        state_pairs = [
            (
                ee.Feature(
                    ee.Geometry.Point([
                        STATE_RES_COORDS_OVERRIDE.get(r[0], (r[6], r[7]))[1],
                        STATE_RES_COORDS_OVERRIDE.get(r[0], (r[6], r[7]))[0],
                    ]).buffer(10000),
                    {"key": f"S|{r[0]}"},
                ),
                ee.Feature(ee.Geometry.Point([r[5], r[4]]).buffer(25000), {"key": f"S|{r[0]}"}),
            )
            for r in INDIA_STATES_33
        ]
        dist_pairs = [
            (
                ee.Feature(
                    ee.Geometry.Point([
                        DISTRICT_RES_COORDS_OVERRIDE.get((r[1], r[0]), (r[6], r[7]))[1],
                        DISTRICT_RES_COORDS_OVERRIDE.get((r[1], r[0]), (r[6], r[7]))[0],
                    ]).buffer(_dist_buf_m(r[1])),
                    {"key": f"D|{r[1]}|{r[0]}"},
                ),
                ee.Feature(ee.Geometry.Point([r[5], r[4]]).buffer(22000), {"key": f"D|{r[1]}|{r[0]}"}),
            )
            for r in ALL_DISTRICT_TUPLES
        ]
        all_chunks = [state_pairs] + [
            dist_pairs[i : i + 135] for i in range(0, len(dist_pairs), 135)
        ]

        inland_mask = build_inland_mask()
        gpm_30_col = (
            ee.ImageCollection("NASA/GPM_L3/IMERG_V07")
            .filterDate(gpm_start_str, end_str)
            .select("precipitation")
        )
        gpm_24_col = (
            ee.ImageCollection("NASA/GPM_L3/IMERG_V07")
            .filterDate(gpm_24h_start_str, end_str)
            .select("precipitation")
        )
        smap_col = (
            ee.ImageCollection("NASA/SMAP/SPL4SMGP/008")
            .filterDate(smap_start_str, end_str)
            .select("sm_rootzone")
        )
        hyd_img = ee.Image.cat([
            gpm_24_col.mean().multiply(24.0).rename("gpm_rain_24h_mm"),
            gpm_30_col.mean().multiply(720.0).rename("gpm_rain_30d_mm"),
            smap_col.mean().rename("sm_rootzone"),
        ])

        gfs_col = (
            ee.ImageCollection("NOAA/GFS0P25")
            .filterDate(gfs_start_str, end_str)
            .select([
                "temperature_2m_above_ground",
                "relative_humidity_2m_above_ground",
                "precipitable_water_entire_atmosphere",
            ])
        )
        gfs_latest = gfs_col.sort("system:time_start", False).first()

        # Use .toList(200) cleanly per batch (< 140 features each) across parallel workers
        def _fc_to_list(fc):
            return fc.toList(200).map(lambda feat: ee.Feature(feat).toDictionary())

        def _query_batch(idx_chunk):
            c_idx, chunk = idx_chunk
            fc_res_c = ee.FeatureCollection([p[0] for p in chunk])
            fc_clim_c = ee.FeatureCollection([p[1] for p in chunk])
            s2_img_c, s2_col_c = build_water_masked_s2_image(fc_res_c, inland_mask, s2_start_str, end_str)
            payload = {
                "s2_list": _fc_to_list(s2_img_c.reduceRegions(collection=fc_res_c, reducer=ee.Reducer.mean(), scale=100 if c_idx > 0 else 90, tileScale=4)),
                "hyd_list": _fc_to_list(hyd_img.reduceRegions(collection=fc_clim_c, reducer=ee.Reducer.mean(), scale=11132, tileScale=4)),
                "gfs_list": _fc_to_list(gfs_latest.reduceRegions(collection=fc_clim_c, reducer=ee.Reducer.mean(), scale=27830, tileScale=4)),
            }
            if c_idx == 0:
                payload["s2_ts"] = s2_col_c.sort("system:time_start", False).first().get("system:time_start")
                payload["gpm_ts"] = gpm_30_col.sort("system:time_start", False).first().get("system:time_start")
                payload["gfs_ts"] = gfs_latest.get("system:time_start")
            return ee.Dictionary(payload).getInfo()

        with ThreadPoolExecutor(max_workers=2) as ex:
            batch_results = list(ex.map(_query_batch, enumerate(all_chunks)))

        def _fmt_utc(ts_ms):
            if not ts_ms:
                return None
            return datetime.fromtimestamp(float(ts_ms) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        head_res = batch_results[0] if batch_results else {}
        s2_utc = _fmt_utc(head_res.get("s2_ts"))
        gpm_utc = _fmt_utc(head_res.get("gpm_ts"))
        gfs_utc = _fmt_utc(head_res.get("gfs_ts"))

        s2_map, gpm_map, gfs_map = {}, {}, {}
        for bres in batch_results:
            for p in (bres.get("s2_list") or []):
                if isinstance(p, dict) and "key" in p:
                    s2_map[p["key"]] = p
            for p in (bres.get("hyd_list") or []):
                if isinstance(p, dict) and "key" in p:
                    gpm_map[p["key"]] = p
            for p in (bres.get("gfs_list") or []):
                if isinstance(p, dict) and "key" in p:
                    gfs_map[p["key"]] = p
        smap_map = gpm_map

        now_ist = datetime.now(IST)
        sync_stamp_ist = now_ist.strftime("%Y-%m-%d %H:%M:%S IST")
        rows = [
            _build_synced_row(
                f"S|{meta[0]}", meta, baseline.get(meta[0], {}),
                s2_map, gpm_map, smap_map, gfs_map, sync_stamp_ist, s2_utc, gpm_utc, gfs_utc, is_district=False,
            )
            for meta in INDIA_STATES_33
        ]
        by_state: dict[str, list[dict[str, Any]]] = {}
        all_dist_rows: list[dict[str, Any]] = []
        for st_name, d_metas in STATE_DISTRICTS_META.items():
            d_rows = [
                _build_synced_row(
                    f"D|{st_name}|{dm[0]}", dm, dist_baseline.get(f"{st_name}|{dm[0]}", {}),
                    s2_map, gpm_map, smap_map, gfs_map, sync_stamp_ist, s2_utc, gpm_utc, gfs_utc, is_district=True,
                )
                for dm in d_metas
            ]
            by_state[st_name] = d_rows
            all_dist_rows.extend(d_rows)
            if st_name in ("Telangana", "Andhra Pradesh"):
                slug = st_name.lower().replace(" ", "_")
                _persist_csv(d_rows, [LIVE_CACHE_DIR / f"{slug}_districts_live.csv"])

        _persist_csv(all_dist_rows, [LIVE_CACHE_DIR / "all_india_districts_live.csv"])
        _persist_csv(rows)
        dur = round(time.time() - t0, 2)
        with _lock:
            _live_payload["source"] = f"Google Earth Engine ({proj}) Sea-Free Live 1-Min Sync"
            _live_payload["sync_count"] = int(_live_payload.get("sync_count", 0)) + 1
            _live_payload["syncing"] = False
            _live_payload["last_sync_ist"] = sync_stamp_ist
            _live_payload["last_sync_epoch_ms"] = int(time.time() * 1000)
            _live_payload["sync_duration_sec"] = dur
            _live_payload["datasets"] = {
                "sentinel2_latest_utc": s2_utc,
                "gpm_imerg_latest_utc": gpm_utc,
                "noaa_gfs_latest_utc": gfs_utc,
                "inland_mask": "USDOS/LSIB_SIMPLE/2017 (-1.2km inland, zero sea)",
            }
            _live_payload["states"] = rows
            _live_payload["districts_by_state"] = by_state
            _live_payload["district_counts"] = {k: len(v) for k, v in by_state.items()}
            _live_payload["error"] = None
            _sync_cond.notify_all()
        logger.info("[GEE-1M] Synced %d States & UTs + %d Districts in %.2fs (S2=%s, GPM=%s, GFS=%s)", len(rows), sum(len(v) for v in by_state.values()), dur, s2_utc, gpm_utc, gfs_utc)
    except Exception as exc:
        msg = str(exc)
        if "429" in msg or "Too Many Requests" in msg or "Restricted Mode" in msg or "concurrency" in msg:
            _ee_cooldown_until = time.time() + 600.0
            logger.warning("GEE quota cooldown active (10m); switching to Open-Meteo + baseline live sync cleanly.")
        else:
            logger.exception("Live GEE sync failed: %s", exc)
        fb = _open_meteo_fallback_sync(baseline, dist_baseline, proj)
        if fb is not None:
            return fb
        with _lock:
            _live_payload["syncing"] = False
            _live_payload["error"] = msg
            _sync_cond.notify_all()

    return get_live_snapshot()


def wait_for_update(last_seen_sync: int, timeout: float = 25.0) -> tuple[bool, dict[str, Any]]:
    """Wait until background sync advances past last_seen_sync or timeout elapses."""
    with _lock:
        cur = int(_live_payload.get("sync_count") or 0)
        if cur > last_seen_sync:
            return True, get_live_snapshot()
        _sync_cond.wait(timeout=timeout)
        new_cur = int(_live_payload.get("sync_count") or 0)
        return (new_cur > last_seen_sync), get_live_snapshot()


def get_live_snapshot() -> dict[str, Any]:
    with _lock:
        last_ms = int(_live_payload.get("last_sync_epoch_ms") or 0)
        elapsed = max(0.0, (time.time() * 1000.0 - last_ms) / 1000.0) if last_ms else 0.0
        next_in = max(0, int(round(SYNC_INTERVAL_SEC - (elapsed % SYNC_INTERVAL_SEC)))) if last_ms else SYNC_INTERVAL_SEC
        by_state_copy = {k: list(v) for k, v in (_live_payload.get("districts_by_state") or {}).items()}
        snap = {
            **{k: v for k, v in _live_payload.items() if k not in ("states", "districts_by_state")},
            "count": len(_live_payload["states"]),
            "next_sync_in_sec": next_in,
            "states": list(_live_payload["states"]),
            "districts": list(_live_payload["states"]),
            "districts_by_state": by_state_copy,
        }
        return snap


def _loop():
    while not _stop_event.is_set():
        started = time.time()
        sync_live_gee_once()
        spent = time.time() - started
        wait_for = max(5.0, SYNC_INTERVAL_SEC - spent)
        if _stop_event.wait(wait_for):
            break


def start_background_sync() -> None:
    global _worker_started
    _seed_initial_payload()
    with _lock:
        if _worker_started:
            return
        _worker_started = True
    t = threading.Thread(target=_loop, name="AquaTwin-GEE-1MinSync", daemon=True)
    t.start()
