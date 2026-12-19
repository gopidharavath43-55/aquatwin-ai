import asyncio
import csv
import json
import logging
import math
import os
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

logger = logging.getLogger("aquatwin.security")
IS_PROD = os.getenv("ENV", "development").lower() == "production"


@asynccontextmanager
async def lifespan(app_inst: FastAPI):
    try:
        from backend.gee_live import start_background_sync
        start_background_sync()
    except Exception as exc:
        logger.warning("GEE live background sync init warning: %s", exc)
    yield


# 1. Disable public Swagger/OpenAPI docs in production
app = FastAPI(
    title="AquaTwin AI Backend",
    lifespan=lifespan,
    docs_url=None if IS_PROD else "/docs",
    redoc_url=None if IS_PROD else "/redoc",
    openapi_url=None if IS_PROD else "/openapi.json",
)

# AQUATWIN_ZERO_TRUST_V1
try:
    import sys as _at_sys
    from pathlib import Path as _at_Path
    _at_root = str(_at_Path(__file__).resolve().parent.parent)
    if _at_root not in _at_sys.path:
        _at_sys.path.insert(0, _at_root)
    from backend.zero_trust_shield import attach_zero_trust as _attach_zero_trust
    _attach_zero_trust(app)
except Exception as _at_zt_err:
    import logging as _at_log
    _at_log.getLogger("aquatwin.zero_trust").warning("Zero-trust shield skipped: %s", _at_zt_err)



# 2. Strict CORS allowlist (no wildcard "*")
ALLOWED_ORIGINS = [
    "https://www-gold-five.vercel.app",
    "https://www-gopi-e215.vercel.app",
    "https://aquatwin-ai.vercel.app",
    "https://localhost",
    "capacitor://localhost",
    "http://localhost",
    "http://127.0.0.1:3050",
    "http://localhost:3050",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
    "http://127.0.0.1:5500",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization", "X-App-Client", "X-API-Key", "X-AquaTwin-Timestamp", "X-AquaTwin-Signature"],
)

# 3. Burst & DDoS rate limiting
limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)

BASE_DIR = Path(__file__).resolve().parent

@app.middleware("http")
async def security_headers_and_size_guard(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > 16384:
        return JSONResponse(
            status_code=413,
            content={"ok": False, "code": "PAYLOAD_TOO_LARGE", "message": "Request payload exceeds 16 KB limit."},
        )
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    return response



# 4. Convert all unexpected/unwanted errors into clean, expected JSON
@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={
            "ok": False,
            "code": "RATE_LIMITED",
            "message": "Too many requests. Please wait a minute and try again.",
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "ok": False,
            "code": "INVALID_INPUT",
            "message": "One or more input fields are invalid or outside allowed limits.",
        },
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "ok": False,
            "code": f"HTTP_{exc.status_code}",
            "message": str(exc.detail),
        },
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "ok": False,
            "code": "SERVER_ERROR",
            "message": "Something went wrong. Please try again later.",
        },
    )


# 5. Strict input validation & numeric bounds
class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    district: str = Field(..., min_length=2, max_length=60, pattern=r"^[A-Za-z0-9\s\-&.]+$")
    rainfall_change_pct: float = Field(0.0, ge=-50.0, le=50.0)
    temp_change_c: float = Field(0.0, ge=-3.0, le=5.0)
    pollution_load_pct: float = Field(0.0, ge=-30.0, le=50.0)


def find_csv():
    # Restricted strictly to project data directories (never scan user Downloads)
    live_csv = BASE_DIR / "live_cache" / "india_water_data.csv"
    if live_csv.exists():
        return live_csv
    data_dirs = [BASE_DIR.parent / "data", BASE_DIR / "data"]
    for d in data_dirs:
        if d.exists():
            candidates = sorted(d.rglob("*.csv"))
            for f in candidates:
                if "india" in f.name.lower():
                    return f
            for f in candidates:
                if "telangana" in f.name.lower():
                    return f
    return None


def to_value(val):
    if val is None or val.strip() == "":
        return None
    try:
        num = float(val)
        return round(num, 4) if math.isfinite(num) else None
    except ValueError:
        return val.strip()


def get_status(turbidity, water_pct, res_pct=65.0, gw_ext=48.0, qty_score=None):
    q = float(qty_score) if qty_score is not None else 70.0
    rp = float(res_pct) if res_pct is not None else 65.0
    ge = float(gw_ext) if gw_ext is not None else 48.0
    wp = float(water_pct) if water_pct is not None else 3.5
    if ge >= 100.0 or rp < 35.0 or q < 48.0:
        return "Water Deficit"
    if rp < 55.0 or wp < 1.2 or q < 64.0 or ge >= 80.0:
        return "Low Water"
    return "Normal"


def compute_ai_metrics(
    turbidity,
    water_pct,
    ndwi,
    ndci=-0.05,
    res_pct=65.0,
    poll_idx=36.0,
    gw_ext=48.0,
    jrc_max_pct=0.0,
    gw_depth=8.0,
    spi_6m=0.0,
    rain_dep=0.0,
):
    from ml.gee_water_engine import score_real_water_quantity
    w = water_pct if water_pct is not None else 3.5
    rp = float(res_pct) if res_pct is not None else 65.0
    status, qty_score, risk, action = score_real_water_quantity(
        fill_pct=rp,
        water_pct=w,
        jrc_max_pct=jrc_max_pct,
        ndwi_mean=ndwi if ndwi is not None else 0.0,
        gw_ext=gw_ext,
        gw_depth=gw_depth,
        spi_6m=spi_6m,
        rain_dep=rain_dep,
    )
    return {
        "water_quantity_idx": qty_score,
        "water_deficit_pct": round(max(0.0, 100.0 - qty_score), 1),
        "wqi_score": qty_score,
        "status": status,
        "risk_level": risk,
        "ai_recommendation": action,
    }


def load_all_districts():
    csv_path = find_csv()
    if not csv_path:
        return []

    records = []
    with open(csv_path, mode="r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            row.pop("system:index", None)
            row.pop(".geo", None)
            item = {k: to_value(v) for k, v in row.items() if k}
            ai = compute_ai_metrics(
                item.get("turbidity_index"),
                item.get("water_coverage_pct"),
                item.get("ndwi_mean"),
                res_pct=item.get("res_storage_pct") or 65.0,
                gw_ext=item.get("gw_extraction_pct") or 48.0,
                gw_depth=item.get("gw_depth_mbgl") or 8.0,
            )
            item.update(ai)
            item["status"] = get_status(
                item.get("turbidity_index"),
                item.get("water_coverage_pct"),
                item.get("res_storage_pct"),
                item.get("gw_extraction_pct"),
                item.get("water_quantity_idx"),
            )
            records.append(item)
    return records


@app.get("/")
@limiter.limit("60/minute")
def home(request: Request):
    return {"ok": True, "message": "AquaTwin AI backend is running!"}


@app.get("/health")
@limiter.limit("60/minute")
def health(request: Request):
    return {"ok": True, "status": "online", "service": "AquaTwin AI FastAPI"}


@app.get("/live-gee")
@limiter.limit("60/minute")
def get_live_gee(request: Request):
    from backend.gee_live import get_live_snapshot
    return get_live_snapshot()


_ACTIVE_SSE_STREAMS = 0
_MAX_SSE_STREAMS = 32
_MAX_SSE_LIFETIME_SEC = 1800.0


@app.get("/live-gee/stream")
@limiter.limit("30/minute")
async def stream_live_gee(request: Request):
    """Server-Sent Events push stream for automatic background GEE telemetry updates."""
    global _ACTIVE_SSE_STREAMS
    if _ACTIVE_SSE_STREAMS >= _MAX_SSE_STREAMS:
        raise HTTPException(status_code=429, detail="Live stream capacity reached. Please retry shortly.")
    from backend.gee_live import get_live_snapshot, wait_for_update
    import time as _sse_time

    _ACTIVE_SSE_STREAMS += 1

    async def event_gen():
        global _ACTIVE_SSE_STREAMS
        started = _sse_time.monotonic()
        try:
            snap = await run_in_threadpool(get_live_snapshot)
            last_seen = int(snap.get("sync_count") or 0)
            yield f"data: {json.dumps(snap, separators=(',', ':'))}\n\n"
            while (_sse_time.monotonic() - started) < _MAX_SSE_LIFETIME_SEC:
                if await request.is_disconnected():
                    break
                changed, next_snap = await run_in_threadpool(wait_for_update, last_seen, 22.0)
                if await request.is_disconnected():
                    break
                if changed:
                    last_seen = int(next_snap.get("sync_count") or last_seen)
                    yield f"data: {json.dumps(next_snap, separators=(',', ':'))}\n\n"
                else:
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.1)
        finally:
            _ACTIVE_SSE_STREAMS = max(0, _ACTIVE_SSE_STREAMS - 1)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.post("/gee/sync-now")
@limiter.limit("15/minute")
def trigger_live_gee_sync(request: Request):
    from backend.gee_live import sync_live_gee_once
    return sync_live_gee_once()


@app.get("/states")
@app.get("/districts")
@limiter.limit("30/minute")
def get_districts(request: Request):
    from backend.gee_live import get_live_snapshot
    snap = get_live_snapshot()
    records = snap.get("states") or load_all_districts()
    if not records:
        raise HTTPException(status_code=503, detail="State data temporarily unavailable.")
    return {
        "ok": True,
        "count": len(records),
        "sync_count": snap.get("sync_count", 0),
        "last_sync_ist": snap.get("last_sync_ist"),
        "next_sync_in_sec": snap.get("next_sync_in_sec", 60),
        "datasets": snap.get("datasets", {}),
        "states": records,
        "districts": records,
    }


@app.get("/states/{state_name}/districts")
@limiter.limit("30/minute")
def get_state_districts(state_name: str, request: Request):
    clean_state = state_name.strip()
    if not _CLOUD_DISTRICT_RE.match(clean_state):
        raise HTTPException(status_code=400, detail="Invalid state parameter format.")
    from backend.gee_live import get_live_snapshot
    snap = get_live_snapshot()
    by_state = snap.get("districts_by_state") or {}
    key_l = clean_state.lower()
    matched_name = next((k for k in by_state if k.lower() == key_l), None)
    if not matched_name:
        raise HTTPException(status_code=404, detail="District pack not found for requested state.")
    items = by_state[matched_name]
    return {
        "ok": True,
        "state": matched_name,
        "count": len(items),
        "sync_count": snap.get("sync_count", 0),
        "last_sync_ist": snap.get("last_sync_ist"),
        "datasets": snap.get("datasets", {}),
        "districts": items,
    }


@app.post("/simulate")
@limiter.limit("20/minute")
def simulate_digital_twin(request: Request, req: SimulationRequest):
    from backend.gee_live import get_live_snapshot
    snap = get_live_snapshot()
    records = list(snap.get("states") or load_all_districts())
    for items in (snap.get("districts_by_state") or {}).values():
        records.extend(items or [])
    req_key = req.district.strip().lower()
    target = next(
        (d for d in records if str(d.get("district") or d.get("state") or "").lower() == req_key),
        None,
    )
    if not target:
        raise HTTPException(status_code=404, detail="Requested state/UT was not found.")

    base_turb = target.get("turbidity_index") or 1.05
    base_water = target.get("water_coverage_pct") or 1.5
    base_ndwi = target.get("ndwi_mean") or -0.45
    base_res = target.get("res_storage_pct") or 65.0
    base_jrc = target.get("jrc_max_pct") or 0.0
    base_gw_ext = target.get("gw_extraction_pct") or 48.0
    base_gw_d = target.get("gw_depth_mbgl") or 8.0
    base_spi = target.get("spi_6m_proxy") or 0.0
    base_dep = target.get("rain_departure_pct") or 0.0

    # Simulate physical Water Quantity drivers: rainfall inflow, evaporation loss, and extraction demand load
    water_factor = 1.0 + (req.rainfall_change_pct * 0.009) - (req.temp_change_c * 0.045) - (req.pollution_load_pct * 0.003)
    sim_water = round(max(0.1, base_water * water_factor), 4)
    sim_res = round(max(5.0, min(99.5, base_res * (1.0 + req.rainfall_change_pct * 0.006 - req.temp_change_c * 0.025 - req.pollution_load_pct * 0.004))), 1)
    sim_gw_ext = round(max(5.0, min(175.0, base_gw_ext * (1.0 + req.pollution_load_pct / 100.0) - req.rainfall_change_pct * 0.25 + max(0.0, req.temp_change_c) * 1.4)), 1)
    sim_gw_d = round(max(1.2, min(26.0, base_gw_d + (sim_gw_ext - base_gw_ext) * 0.055 - req.rainfall_change_pct * 0.025 + req.temp_change_c * 0.14)), 2)
    sim_turb = round(max(0.4, base_turb + max(0.0, req.rainfall_change_pct) * 0.0012), 4)
    sim_ndwi = round(max(-1.0, min(1.0, base_ndwi + (sim_water - base_water) * 0.04)), 4)
    sim_spi = round(max(-3.0, min(3.0, base_spi + req.rainfall_change_pct * 0.03 - req.temp_change_c * 0.12)), 2)
    sim_dep = round(max(-95.0, min(150.0, base_dep + req.rainfall_change_pct)), 1)

    sim_ai = compute_ai_metrics(
        sim_turb, sim_water, sim_ndwi, res_pct=sim_res, gw_ext=sim_gw_ext,
        jrc_max_pct=base_jrc, gw_depth=sim_gw_d, spi_6m=sim_spi, rain_dep=sim_dep,
    )
    sim_status = sim_ai["status"]

    forecast_6m = []
    for m in range(1, 7):
        ratio = m / 6.0
        m_turb = round(base_turb + (sim_turb - base_turb) * ratio, 4)
        m_water = round(base_water + (sim_water - base_water) * ratio, 4)
        m_ndwi = round(base_ndwi + (sim_ndwi - base_ndwi) * ratio, 4)
        m_res = round(base_res + (sim_res - base_res) * ratio, 1)
        m_ext = round(base_gw_ext + (sim_gw_ext - base_gw_ext) * ratio, 1)
        m_gwd = round(base_gw_d + (sim_gw_d - base_gw_d) * ratio, 2)
        m_spi = round(base_spi + (sim_spi - base_spi) * ratio, 2)
        m_dep = round(base_dep + (sim_dep - base_dep) * ratio, 1)
        m_ai = compute_ai_metrics(
            m_turb, m_water, m_ndwi, res_pct=m_res, gw_ext=m_ext,
            jrc_max_pct=base_jrc, gw_depth=m_gwd, spi_6m=m_spi, rain_dep=m_dep,
        )
        forecast_6m.append({
            "month": f"Month +{m}",
            "water_quantity_idx": m_ai["water_quantity_idx"],
            "water_deficit_pct": m_ai["water_deficit_pct"],
            "res_storage_pct": m_res,
            "gw_depth_mbgl": m_gwd,
            "water_coverage_pct": m_water,
            "wqi_score": m_ai["wqi_score"],
        })

    return {
        "ok": True,
        "district": target["district"],
        "inputs": req.model_dump(),
        "baseline": {
            "water_quantity_idx": target.get("water_quantity_idx") or target.get("wqi_score"),
            "res_storage_pct": base_res,
            "gw_depth_mbgl": base_gw_d,
            "water_coverage_pct": base_water,
            "status": target["status"],
            "wqi_score": target.get("wqi_score"),
        },
        "simulated": {
            "water_quantity_idx": sim_ai["water_quantity_idx"],
            "water_deficit_pct": sim_ai["water_deficit_pct"],
            "res_storage_pct": sim_res,
            "gw_depth_mbgl": sim_gw_d,
            "gw_extraction_pct": sim_gw_ext,
            "water_coverage_pct": sim_water,
            "ndwi_mean": sim_ndwi,
            "status": sim_status,
            **sim_ai,
        },
        "forecast_6m": forecast_6m,
    }

# AQUATWIN_CLOUD_3Y_FORECAST
import hmac as _cloud_hmac
import json as _cloud_json
import os as _cloud_os
import re as _cloud_re

_CLOUD_DISTRICT_RE = _cloud_re.compile(r"^[A-Za-z0-9\s\-&.]{2,64}$")
_CLOUD_TOKEN = _cloud_os.environ.get("AQUATWIN_CLIENT_TOKEN", "aquatwin-v1")

@app.get("/forecast/{district}")
def cloud_multimodal_forecast(district: str, request: Request):
    supplied = request.headers.get("X-App-Client", "")
    if not _cloud_hmac.compare_digest(supplied, _CLOUD_TOKEN):
        raise HTTPException(status_code=403, detail="Valid X-App-Client header required.")
    clean = district.strip()
    if not _CLOUD_DISTRICT_RE.match(clean):
        raise HTTPException(status_code=400, detail="Invalid state/UT name.")

    pred_file = BASE_DIR.parent / "ml" / "ml_predictions.json"
    if not pred_file.exists():
        raise HTTPException(status_code=503, detail="Forecast bundle not available.")

    bundle = _cloud_json.loads(pred_file.read_text(encoding="utf-8"))
    key = clean.lower()
    pool = list(bundle.get("states") or bundle.get("districts") or [])
    for items in (bundle.get("state_districts") or {}).values():
        pool.extend(items or [])
    for item in pool:
        item_name = str(item.get("district") or item.get("state") or "")
        if item_name.lower() == key:
            return {
                "ok": True,
                "state": item.get("state") or item["district"],
                "district": item["district"],
                "model_version": bundle.get("model_version", "AquaTwin-India-10Y-MultiModal-v5-WaterQuantity"),
                "trained_window": bundle.get("trained_window", "120 months (10Y: 7+3)"),
                "reservoir_name": item.get("reservoir_name"),
                "river_basin": item.get("river_basin"),
                "hydro_stress_index": item.get("hydro_stress_index"),
                "horizons": {
                    "now": {"water_quantity": item.get("water_quantity_idx") or item.get("wqi_score"), "water_deficit_pct": item.get("water_deficit_pct"), "wqi": item.get("wqi_score"), "gw_depth_mbgl": item.get("gw_depth_mbgl"), "res_storage_pct": item.get("res_storage_pct"), "rainfall_mm": item.get("rainfall_mm")},
                    "+1M": {"water_quantity": item.get("qty_1m") or item.get("lstm_1m_wqi"), "wqi": item.get("lstm_1m_wqi"), "gw_depth_mbgl": item.get("gw_pred_1m"), "res_storage_pct": item.get("res_pred_1m"), "rainfall_mm": item.get("rain_pred_1m")},
                    "+2M": {"water_quantity": item.get("qty_2m") or item.get("lstm_2m_wqi"), "wqi": item.get("lstm_2m_wqi"), "gw_depth_mbgl": item.get("gw_pred_2m"), "res_storage_pct": item.get("res_pred_2m"), "rainfall_mm": item.get("rain_pred_2m")},
                    "+6M": {"water_quantity": item.get("qty_6m") or item.get("lstm_6m_wqi"), "wqi": item.get("lstm_6m_wqi"), "gw_depth_mbgl": item.get("gw_pred_6m"), "res_storage_pct": item.get("res_pred_6m"), "rainfall_mm": item.get("rain_pred_6m")},
                    "+1Y": {"water_quantity": item.get("qty_1y") or item.get("lstm_1y_wqi"), "wqi": item.get("lstm_1y_wqi"), "gw_depth_mbgl": item.get("gw_pred_1y"), "res_storage_pct": item.get("res_pred_1y"), "rainfall_mm": item.get("rain_pred_1y")},
                },
            }
    raise HTTPException(status_code=404, detail="District not found.")
