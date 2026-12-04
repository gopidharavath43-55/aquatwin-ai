"""
AquaTwin AI — Live 1-Minute All-India Google Earth Engine (GEE) Sync Engine
Continuously queries Google Earth Engine every 60 seconds across all 36 Indian
States & UTs for latest Sentinel-2 water optical telemetry, NASA GPM IMERG
half-hourly precipitation, and NOAA GFS 0.25-deg meteorology.
"""

from __future__ import annotations

import csv
import json
import logging
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import ee

from ml.collect_india_gee_3y import INDIA_STATES_36

logger = logging.getLogger("aquatwin.gee_live")

IST = timezone(timedelta(hours=5, minutes=30))
ROOT_DIR = Path(__file__).resolve().parent.parent
PROJECT_FILE = ROOT_DIR / "ml" / "gee_project.txt"
PRED_FILE = ROOT_DIR / "ml" / "ml_predictions.json"
CSV_TARGETS = [
    ROOT_DIR / "data" / "india_water_data.csv",
    ROOT_DIR / "backend" / "india_water_data.csv",
    ROOT_DIR / "india_water_data.csv",
]

SYNC_INTERVAL_SEC = 60

_lock = threading.RLock()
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
    },
    "states": [],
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


def _score_water(turb: float, water_pct: float, ndwi: float, poll_idx: float = 42.0) -> tuple[str, float, str, str]:
    if turb >= 1.15:
        status = "High Turbidity"
    elif water_pct < 1.0:
        status = "Low Water"
    else:
        status = "Normal"

    score = 88.0 - max(0.0, (turb - 0.95) * 110.0) + min(10.0, water_pct * 2.2) + (ndwi + 0.5) * 20.0
    score -= max(0.0, (poll_idx - 55.0) * 0.12)
    wqi = round(max(15.0, min(98.0, score)), 1)

    if wqi < 55:
        risk = "High Risk"
        rec = "Deploy sediment filtration & curb runoff immediately."
    elif wqi < 72:
        risk = "Moderate Risk"
        rec = "Increase Sentinel-2 monitoring & balance reservoir inflow."
    else:
        risk = "Low Risk"
        rec = "Water clarity and storage levels are within safe targets."

    if water_pct < 1.0:
        rec = "Trigger drought conservation plan & prioritize groundwater recharge."
    return status, wqi, risk, rec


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


def _seed_initial_payload() -> None:
    base = _load_baseline_map()
    rows = []
    for meta in INDIA_STATES_36:
        name, kind, basin, region, lat, lng, res_lat, res_lng, res_name, cap_tmc, norm_rain, gw_b, gw_ext_b, urb = meta
        b = base.get(name, {})
        ndwi = float(b.get("ndwi_mean", -0.45))
        turb = float(b.get("turbidity_index", 0.92))
        water = float(b.get("water_coverage_pct", 3.5))
        poll = float(b.get("pollution_idx", 35.0 + urb * 22.0))
        status, wqi_calc, risk, rec = _score_water(turb, water, ndwi, poll)
        wqi = float(b.get("xgb_wqi", wqi_calc))
        rows.append({
            **b,
            "state": name,
            "district": name,
            "state_type": kind,
            "region": region,
            "river_basin": b.get("river_basin", basin),
            "reservoir_name": b.get("reservoir_name", res_name),
            "latitude": lat,
            "longitude": lng,
            "res_lat": res_lat,
            "res_lng": res_lng,
            "ndwi_mean": ndwi,
            "ndmi_proxy": float(b.get("ndmi_proxy", 0.14)),
            "turbidity_index": turb,
            "water_coverage_pct": water,
            "pollution_idx": poll,
            "status": status,
            "wqi_score": round(wqi, 1),
            "xgb_wqi": round(wqi, 1),
            "risk_level": risk,
            "ai_recommendation": rec,
            "last_satellite_sync": b.get("last_satellite_sync", "Seeded Baseline"),
        })
    with _lock:
        if not _live_payload["states"]:
            _live_payload["states"] = rows
            if rows:
                _live_payload["last_sync_ist"] = rows[0].get("last_satellite_sync")


def _persist_csv(rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    cols = [
        "state", "district", "state_type", "region", "latitude", "longitude",
        "ndwi_mean", "ndmi_proxy", "turbidity_index", "water_coverage_pct",
        "rainfall_mm", "temp_c", "gw_depth_mbgl", "gw_extraction_pct",
        "reservoir_name", "res_storage_pct", "wqi_score", "last_satellite_sync",
    ]
    for path in CSV_TARGETS:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                for r in rows:
                    w.writerow({c: r.get(c, "") for c in cols})
        except Exception as exc:
            logger.warning("Failed writing CSV %s: %s", path, exc)


def sync_live_gee_once() -> dict[str, Any]:
    """Fetch fresh real-time Sentinel-2 + GPM IMERG + NOAA GFS across all 36 States & UTs."""
    t0 = time.time()
    proj = _ensure_ee()
    baseline = _load_baseline_map()

    with _lock:
        _live_payload["syncing"] = True

    try:
        end_utc = datetime.now(timezone.utc)
        end_str = (end_utc + timedelta(days=1)).strftime("%Y-%m-%d")
        s2_start_str = (end_utc - timedelta(days=65)).strftime("%Y-%m-%d")
        gpm_start_str = (end_utc - timedelta(days=5)).strftime("%Y-%m-%d")
        gfs_start_str = (end_utc - timedelta(days=5)).strftime("%Y-%m-%d")

        fc_res = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Point([r[7], r[6]]).buffer(14000), {"state": r[0]})
            for r in INDIA_STATES_36
        ])
        fc_climate = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Point([r[5], r[4]]).buffer(35000), {"state": r[0]})
            for r in INDIA_STATES_36
        ])

        def mask_s2(img):
            scl = img.select("SCL")
            return img.updateMask(scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10)))

        s2_col = (
            ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterBounds(fc_res)
            .filterDate(s2_start_str, end_str)
            .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 45))
            .map(mask_s2)
        )
        s2_med = s2_col.median()
        b3 = s2_med.select("B3").toFloat()
        b4 = s2_med.select("B4").toFloat()
        b8 = s2_med.select("B8").toFloat()
        b11 = s2_med.select("B11").toFloat()
        ndwi = b3.subtract(b8).divide(b3.add(b8).add(1e-6)).rename("ndwi_mean")
        ndmi = b8.subtract(b11).divide(b8.add(b11).add(1e-6)).rename("ndmi_proxy")
        turb = b4.divide(b3.add(1.0)).rename("turbidity_index")
        water_pct = ndwi.gt(0.0).multiply(100.0).rename("water_coverage_pct")
        s2_img = ee.Image.cat([ndwi, ndmi, turb, water_pct])

        gpm_col = (
            ee.ImageCollection("NASA/GPM_L3/IMERG_V07")
            .filterDate(gpm_start_str, end_str)
            .select("precipitation")
        )
        gpm_mean = gpm_col.mean().multiply(24.0).rename("gpm_rain_24h_mm")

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

        # Batch metadata + regional reductions in a single GEE server round-trip!
        result = ee.Dictionary({
            "s2_fc": s2_img.reduceRegions(collection=fc_res, reducer=ee.Reducer.mean(), scale=120, tileScale=4),
            "gpm_fc": gpm_mean.reduceRegions(collection=fc_climate, reducer=ee.Reducer.mean(), scale=27830, tileScale=4),
            "gfs_fc": gfs_latest.reduceRegions(collection=fc_climate, reducer=ee.Reducer.mean(), scale=27830, tileScale=4),
            "s2_ts": s2_col.sort("system:time_start", False).first().get("system:time_start"),
            "gpm_ts": gpm_col.sort("system:time_start", False).first().get("system:time_start"),
            "gfs_ts": gfs_latest.get("system:time_start"),
        }).getInfo()

        def _fmt_utc(ts_ms):
            if not ts_ms:
                return None
            return datetime.fromtimestamp(float(ts_ms) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        s2_utc = _fmt_utc(result.get("s2_ts"))
        gpm_utc = _fmt_utc(result.get("gpm_ts"))
        gfs_utc = _fmt_utc(result.get("gfs_ts"))

        s2_map = {
            f["properties"]["state"]: f["properties"]
            for f in (result.get("s2_fc") or {}).get("features", [])
            if "state" in f.get("properties", {})
        }
        gpm_map = {
            f["properties"]["state"]: f["properties"]
            for f in (result.get("gpm_fc") or {}).get("features", [])
            if "state" in f.get("properties", {})
        }
        gfs_map = {
            f["properties"]["state"]: f["properties"]
            for f in (result.get("gfs_fc") or {}).get("features", [])
            if "state" in f.get("properties", {})
        }

        now_ist = datetime.now(IST)
        sync_stamp_ist = now_ist.strftime("%Y-%m-%d %H:%M:%S IST")
        rows: list[dict[str, Any]] = []

        for meta in INDIA_STATES_36:
            name, kind, basin, region, lat, lng, res_lat, res_lng, res_name, cap_tmc, norm_rain, gw_b, gw_ext_b, urb = meta
            b = baseline.get(name, {})
            s2_p = s2_map.get(name, {})
            gpm_p = gpm_map.get(name, {})
            gfs_p = gfs_map.get(name, {})

            raw_ndwi = s2_p.get("ndwi_mean")
            raw_ndmi = s2_p.get("ndmi_proxy")
            raw_turb = s2_p.get("turbidity_index")
            raw_wpct = s2_p.get("water_coverage_pct")

            ndwi_val = float(raw_ndwi) if raw_ndwi is not None and math.isfinite(float(raw_ndwi)) else float(b.get("ndwi_mean", -0.42))
            ndmi_val = float(raw_ndmi) if raw_ndmi is not None and math.isfinite(float(raw_ndmi)) else float(b.get("ndmi_proxy", 0.14))
            turb_raw = float(raw_turb) if raw_turb is not None and math.isfinite(float(raw_turb)) else float(b.get("turbidity_index", 0.90))
            wpct_raw = float(raw_wpct) if raw_wpct is not None and math.isfinite(float(raw_wpct)) else float(b.get("water_coverage_pct", 3.5))

            ndwi_val = round(max(-0.85, min(0.75, ndwi_val)), 4)
            ndmi_val = round(max(-0.45, min(0.65, ndmi_val)), 4)
            turb_val = round(max(0.55, min(1.85, turb_raw)), 4)
            water_val = round(max(0.25, min(45.0, wpct_raw)), 4)

            gpm_24 = gpm_p.get("gpm_rain_24h_mm")
            rain_live_24h = round(max(0.0, float(gpm_24)), 2) if gpm_24 is not None and math.isfinite(float(gpm_24)) else 0.0

            gfs_t = gfs_p.get("temperature_2m_above_ground")
            temp_c = round(float(gfs_t), 1) if gfs_t is not None and math.isfinite(float(gfs_t)) else float(b.get("temp_c", 24.0))

            gfs_rh = gfs_p.get("relative_humidity_2m_above_ground")
            humidity_pct = round(max(5.0, min(100.0, float(gfs_rh))), 1) if gfs_rh is not None and math.isfinite(float(gfs_rh)) else float(b.get("humidity_pct", 55.0))

            gfs_pwat = gfs_p.get("precipitable_water_entire_atmosphere")
            pwat_mm = round(max(0.0, float(gfs_pwat)), 1) if gfs_pwat is not None and math.isfinite(float(gfs_pwat)) else 20.0

            poll_idx = float(b.get("pollution_idx", round(26.0 + urb * 32.0, 2)))
            status, wqi_val, risk, rec = _score_water(turb_val, water_val, ndwi_val, poll_idx)

            rows.append({
                **b,
                "state": name,
                "district": name,
                "state_type": kind,
                "region": region,
                "latitude": lat,
                "longitude": lng,
                "res_lat": res_lat,
                "res_lng": res_lng,
                "river_basin": b.get("river_basin", basin),
                "reservoir_name": b.get("reservoir_name", res_name),
                "ndwi_mean": ndwi_val,
                "ndmi_proxy": ndmi_val,
                "turbidity_index": turb_val,
                "water_coverage_pct": water_val,
                "rainfall_mm": float(b.get("rainfall_mm", rain_live_24h)),
                "rain_live_24h_mm": rain_live_24h,
                "temp_c": temp_c,
                "humidity_pct": humidity_pct,
                "precipitable_water_mm": pwat_mm,
                "pollution_idx": poll_idx,
                "gw_depth_mbgl": float(b.get("gw_depth_mbgl", gw_b)),
                "gw_extraction_pct": float(b.get("gw_extraction_pct", gw_ext_b)),
                "res_storage_pct": float(b.get("res_storage_pct", 85.0)),
                "status": status,
                "wqi_score": wqi_val,
                "xgb_wqi": wqi_val,
                "risk_level": risk,
                "ai_recommendation": rec,
                "last_satellite_sync": sync_stamp_ist,
                "gee_s2_latest_utc": s2_utc,
                "gee_gpm_latest_utc": gpm_utc,
                "gee_gfs_latest_utc": gfs_utc,
            })

        _persist_csv(rows)
        dur = round(time.time() - t0, 2)
        with _lock:
            _live_payload["source"] = f"Google Earth Engine ({proj}) Live 1-Min Sync"
            _live_payload["sync_count"] = int(_live_payload.get("sync_count", 0)) + 1
            _live_payload["syncing"] = False
            _live_payload["last_sync_ist"] = sync_stamp_ist
            _live_payload["last_sync_epoch_ms"] = int(time.time() * 1000)
            _live_payload["sync_duration_sec"] = dur
            _live_payload["datasets"] = {
                "sentinel2_latest_utc": s2_utc,
                "gpm_imerg_latest_utc": gpm_utc,
                "noaa_gfs_latest_utc": gfs_utc,
            }
            _live_payload["states"] = rows
            _live_payload["error"] = None
        logger.info("[GEE-1M] Synced all 36 States & UTs in %.2fs (S2=%s, GPM=%s, GFS=%s)", dur, s2_utc, gpm_utc, gfs_utc)
    except Exception as exc:
        logger.exception("Live GEE sync failed: %s", exc)
        with _lock:
            _live_payload["syncing"] = False
            _live_payload["error"] = str(exc)

    return get_live_snapshot()


def get_live_snapshot() -> dict[str, Any]:
    with _lock:
        last_ms = int(_live_payload.get("last_sync_epoch_ms") or 0)
        elapsed = max(0.0, (time.time() * 1000.0 - last_ms) / 1000.0) if last_ms else 0.0
        next_in = max(0, int(round(SYNC_INTERVAL_SEC - (elapsed % SYNC_INTERVAL_SEC)))) if last_ms else SYNC_INTERVAL_SEC
        snap = {
            **{k: v for k, v in _live_payload.items() if k != "states"},
            "count": len(_live_payload["states"]),
            "next_sync_in_sec": next_in,
            "states": list(_live_payload["states"]),
            "districts": list(_live_payload["states"]),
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
