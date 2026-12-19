"""
AquaTwin AI — Convert 10Y & 3Y Datasets + Retrained Models + All 36 States & 790 Districts
to Hydrological Water Quantity Index (0-100) & Water Quantity Shortage Metrics.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import xgboost as xgb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ML_DIR = os.path.join(ROOT, "ml")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)

from ml.gee_water_engine import compute_surface_water_ratio, score_real_water_quantity
from ml.collect_state_districts_gee_10y import STATE_DISTRICTS_META
from ml import train_india_10y_models

IST = timezone(timedelta(hours=5, minutes=30))
DATA_10Y = os.path.join(ML_DIR, "data_10y")
DATA_3Y = os.path.join(ML_DIR, "data_3y")
MODELS_DIR = os.path.join(ML_DIR, "models_10y")


def compute_vector_quantity(df: pd.DataFrame) -> np.ndarray:
    """Vectorized mirror of gee_water_engine.score_real_water_quantity."""
    res_p = np.clip(pd.to_numeric(df["res_storage_pct"], errors="coerce").fillna(55.0).values, 2.0, 100.0)
    cw = pd.to_numeric(df["water_coverage_pct"], errors="coerce").fillna(3.0).values
    jm = pd.to_numeric(df.get("jrc_max_pct", 0.0), errors="coerce").fillna(0.0).values
    ndwi = pd.to_numeric(df["ndwi_mean"], errors="coerce").fillna(0.0).values

    surf_jrc = np.clip((cw / np.maximum(0.35, jm)) * 100.0, 2.0, 100.0)
    surf_fb = np.clip(cw * 7.5 + (ndwi + 0.3) * 30.0, 2.0, 100.0)
    surf_p = np.where(jm >= 0.2, surf_jrc, surf_fb)

    gw_ext = np.maximum(0.0, pd.to_numeric(df["gw_extraction_pct"], errors="coerce").fillna(48.0).values)
    gw_d = np.maximum(0.5, pd.to_numeric(df["gw_depth_mbgl"], errors="coerce").fillna(8.0).values)
    gw_avail = np.clip(100.0 - np.maximum(0.0, gw_ext - 20.0) * 0.72 - np.maximum(0.0, gw_d - 5.0) * 1.4, 5.0, 100.0)

    spi = pd.to_numeric(df["spi_6m_proxy"], errors="coerce").fillna(0.0).values
    dep = np.clip(pd.to_numeric(df["rain_departure_pct"], errors="coerce").fillna(0.0).values, -70.0, 70.0)
    rn_avail = np.clip(62.0 + spi * 12.0 + dep * 0.14, 8.0, 100.0)

    qty = np.clip(0.35 * res_p + 0.25 * surf_p + 0.25 * gw_avail + 0.15 * rn_avail, 12.0, 98.0)
    return np.round(qty, 1)


class HybridHydroSeqNet(nn.Module):
    def __init__(self, in_dim: int, out_dim: int = 16):
        super().__init__()
        self.lstm = nn.LSTM(in_dim, 64, num_layers=2, batch_first=True, dropout=0.15)
        self.gru = nn.GRU(in_dim, 48, num_layers=1, batch_first=True)
        self.head = nn.Sequential(
            nn.Linear(64 + 48, 64),
            nn.ReLU(),
            nn.Dropout(0.1),
            nn.Linear(64, out_dim),
        )

    def forward(self, x):
        l_out, _ = self.lstm(x)
        g_out, _ = self.gru(x)
        return self.head(torch.cat([l_out[:, -1, :], g_out[:, -1, :]], dim=-1))


def update_state_csvs() -> None:
    print("[1/4] Updating 10Y & 3Y State Water datasets with physical Water Quantity scores & targets...")
    w_df = pd.read_csv(os.path.join(DATA_10Y, "india_water_10y.csv"))
    g_df = pd.read_csv(os.path.join(DATA_10Y, "india_groundwater_10y.csv"))
    s_df = pd.read_csv(os.path.join(DATA_10Y, "india_reservoirs_10y.csv"))
    r_df = pd.read_csv(os.path.join(DATA_10Y, "india_rainfall_10y.csv"))

    merged = (
        w_df.merge(g_df[["state", "year_month", "gw_depth_mbgl", "gw_extraction_pct"]], on=["state", "year_month"], how="inner")
        .merge(s_df[["state", "year_month", "res_storage_pct"]], on=["state", "year_month"], how="inner")
        .merge(r_df[["state", "year_month", "spi_6m_proxy", "rain_departure_pct"]], on=["state", "year_month"], how="inner")
        .sort_values(["state", "year_month"])
        .reset_index(drop=True)
    )

    qty = compute_vector_quantity(merged)
    merged["wqi_score"] = qty
    merged["water_quantity_idx"] = qty
    merged["water_deficit_pct"] = np.round(100.0 - qty, 1)

    grp = merged.groupby("state")["wqi_score"]
    merged["wqi_lag1"] = grp.shift(1).fillna(merged["wqi_score"]).round(1)
    merged["wqi_lag3"] = grp.shift(3).fillna(merged["wqi_lag1"]).round(1)
    merged["wqi_lag6"] = grp.shift(6).fillna(merged["wqi_lag3"]).round(1)
    merged["target_wqi_1m"] = grp.shift(-1).round(1)
    merged["target_wqi_2m"] = grp.shift(-2).round(1)
    merged["target_wqi_6m"] = grp.shift(-6).round(1)
    merged["target_wqi_12m"] = grp.shift(-12).round(1)

    orig_cols = list(w_df.columns)
    for extra in ("water_quantity_idx", "water_deficit_pct"):
        if extra not in orig_cols:
            orig_cols.append(extra)

    out_10y = merged[orig_cols]
    out_10y.to_csv(os.path.join(DATA_10Y, "india_water_10y.csv"), index=False)
    out_10y[out_10y["year_month"] >= "2023-12"].to_csv(os.path.join(DATA_3Y, "india_water_3y.csv"), index=False)
    print(f"  [PASS] Updated {len(out_10y)} rows in india_water_10y.csv & 3Y slice")


def infer_districts_quantity() -> None:
    print("[3/4] Recalculating 790 districts 10Y quantity history & running retrained ML inference...")
    d_path = os.path.join(DATA_10Y, "state_districts_master_10y.csv")
    master = pd.read_csv(d_path).sort_values(["key", "year_month"]).reset_index(drop=True)

    qty = compute_vector_quantity(master)
    master["wqi_score"] = qty
    grp = master.groupby("key")["wqi_score"]
    master["wqi_lag1"] = grp.shift(1).fillna(master["wqi_score"]).round(1)
    master["wqi_lag3"] = grp.shift(3).fillna(master["wqi_lag1"]).round(1)
    master["wqi_lag6"] = grp.shift(6).fillna(master["wqi_lag3"]).round(1)
    master.to_csv(d_path, index=False)

    FEATURES = [
        "month", "sin_m", "cos_m", "latitude", "longitude", "basin_code",
        "ndwi_mean", "ndmi_proxy", "turbidity_index", "water_coverage_pct",
        "pollution_idx", "wqi_score", "wqi_lag1", "wqi_lag3", "wqi_lag6", "turb_lag1", "water_lag1",
        "gw_depth_mbgl", "gw_extraction_pct", "gw_recharge_mm",
        "gw_lag1", "gw_lag3", "gw_lag6", "gw_lag12", "gw_yoy_chg_m", "ext_lag1", "rech_lag1",
        "res_capacity_tmc", "res_storage_tmc", "res_storage_pct",
        "res_inflow_cusecs", "res_outflow_cusecs", "res_net_flow_ratio",
        "res_lag1", "res_lag3", "res_lag6", "res_lag12", "res_yoy_chg_pct", "inflow_lag1",
        "normal_annual_mm", "normal_rain_mm", "rainfall_mm", "rain_departure_pct",
        "temp_c", "evap_mm", "rain_3m_cum_mm", "rain_6m_cum_mm", "rain_12m_cum_mm", "spi_6m_proxy",
        "rain_lag1", "rain_lag3", "rain_lag6", "rain_lag12",
        "rain_minus_evap", "hydro_stress_index", "res_rain_coupling",
    ]

    xgb_models = {}
    for dom_key in ("wqi", "gw", "res", "rain"):
        xgb_models[dom_key] = {}
        for h_tag in ("1m", "2m", "6m", "1y"):
            m = xgb.XGBRegressor()
            m.load_model(os.path.join(MODELS_DIR, f"india_xgb_{dom_key}_{h_tag}.json"))
            xgb_models[dom_key][h_tag] = m

    ckpt = torch.load(os.path.join(MODELS_DIR, "india_hybrid_lstm_gru_10y.pt"), map_location="cpu", weights_only=True)
    seq_feats = ckpt["seq_feats"]
    scaler_mean = np.array(ckpt["scaler_mean"], dtype=np.float32)
    scaler_scale = np.array(ckpt["scaler_scale"], dtype=np.float32)
    tgt_scales = np.array(ckpt["tgt_scales"], dtype=np.float32)
    net = HybridHydroSeqNet(in_dim=len(seq_feats), out_dim=16)
    net.load_state_dict(ckpt["state_dict"])
    net.eval()

    annual_summary_map = {}
    for dk, dk_grp in master.groupby("key"):
        ann_grp = dk_grp[dk_grp["year"] >= 2017].groupby("year", as_index=False).agg({
            "wqi_score": "mean", "gw_depth_mbgl": "mean", "res_storage_pct": "mean", "rainfall_mm": "sum"
        })
        annual_summary_map[dk] = [
            {
                "y": int(ar["year"]),
                "qty": round(float(ar["wqi_score"]), 1),
                "wqi": round(float(ar["wqi_score"]), 1),
                "gw": round(float(ar["gw_depth_mbgl"]), 2),
                "res": round(float(ar["res_storage_pct"]), 1),
                "rain": round(float(ar["rainfall_mm"]), 0),
            }
            for _, ar in ann_grp.sort_values("year").iterrows()
        ]

    seq_map = {}
    for dk, dk_grp in master.groupby("key"):
        arr = (dk_grp.sort_values("year_month").tail(12)[seq_feats].values.astype(np.float32) - scaler_mean) / np.where(scaler_scale == 0, 1.0, scaler_scale)
        seq_map[dk] = arr

    latest_rows = master.groupby("key", as_index=False).tail(1).sort_values(["parent_state", "district"]).reset_index(drop=True)
    X_all = latest_rows[FEATURES]
    xgb_preds = {
        (dom_key, h_tag): xgb_models[dom_key][h_tag].predict(X_all)
        for dom_key in ("wqi", "gw", "res", "rain")
        for h_tag in ("1m", "2m", "6m", "1y")
    }
    x_seq_batch = torch.tensor(np.stack([seq_map[str(k)] for k in latest_rows["key"]], axis=0), dtype=torch.float32)
    with torch.no_grad():
        dl_mat = net(x_seq_batch).numpy() * tgt_scales[None, :]

    live_stamp = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    by_state: dict[str, list[dict]] = {st: [] for st in STATE_DISTRICTS_META}

    for idx_r, r in latest_rows.iterrows():
        dk = str(r["key"])
        st = str(r["parent_state"])
        dist = str(r["district"])
        dl_vec = dl_mat[idx_r]

        def blend(dom_key, h_tag, dl_idx, lo, hi, digits=2):
            xp = float(xgb_preds[(dom_key, h_tag)][idx_r])
            dp = float(dl_vec[dl_idx])
            return round(float(np.clip(0.65 * xp + 0.35 * dp, lo, hi)), digits)

        qty_1m = blend("wqi", "1m", 0, 12.0, 98.0, 1)
        qty_2m = blend("wqi", "2m", 1, 12.0, 98.0, 1)
        qty_6m = blend("wqi", "6m", 2, 12.0, 98.0, 1)
        qty_1y = blend("wqi", "1y", 3, 12.0, 98.0, 1)
        qty_3m = round(qty_2m * 0.65 + qty_6m * 0.35, 1)

        res_now = float(r["res_storage_pct"])
        wpct_now = float(r["water_coverage_pct"])
        jrc_now = float(r.get("jrc_max_pct", 0.0))
        ndwi_now = float(r["ndwi_mean"])
        gw_ext_now = float(r["gw_extraction_pct"])
        gw_d_now = float(r["gw_depth_mbgl"])
        spi_now = float(r.get("spi_6m_proxy", 0.0))
        dep_now = float(r.get("rain_departure_pct", 0.0))

        surf_now = compute_surface_water_ratio(wpct_now, jrc_now, ndwi_now, res_now)
        status, qty_now, risk, rec = score_real_water_quantity(
            fill_pct=res_now,
            water_pct=wpct_now,
            jrc_max_pct=jrc_now,
            ndwi_mean=ndwi_now,
            gw_ext=gw_ext_now,
            gw_depth=gw_d_now,
            spi_6m=spi_now,
            rain_dep=dep_now,
        )
        deficit_now = round(max(0.0, 100.0 - qty_now), 1)

        item = {
            "state": st,
            "parent_state": st,
            "district": dist,
            "state_type": "District",
            "region": str(r["region"]),
            "latitude": round(float(r["latitude"]), 4),
            "longitude": round(float(r["longitude"]), 4),
            "res_lat": round(float(r["res_lat"]), 4),
            "res_lng": round(float(r["res_lng"]), 4),
            "last_satellite_sync": live_stamp,
            "ndwi_mean": round(ndwi_now, 4),
            "ndmi_proxy": round(float(r["ndmi_proxy"]), 4),
            "ndci_water": round(float(r.get("ndci_water", 0.0)), 4),
            "turbidity_index": round(float(r["turbidity_index"]), 4),
            "water_coverage_pct": round(wpct_now, 4),
            "jrc_max_pct": round(jrc_now, 2),
            "surface_water_pct": surf_now,
            "pollution_idx": round(float(r["pollution_idx"]), 2),
            "status": status,
            "water_quantity_idx": qty_now,
            "qty_score": qty_now,
            "water_deficit_pct": deficit_now,
            "qty_1m": qty_1m,
            "qty_2m": qty_2m,
            "qty_3m": qty_3m,
            "qty_6m": qty_6m,
            "qty_1y": qty_1y,
            "wqi_score": qty_now,
            "xgb_wqi": qty_now,
            "risk_level": risk,
            "ai_recommendation": rec,
            "lstm_1m_wqi": qty_1m,
            "lstm_2m_wqi": qty_2m,
            "lstm_3m_wqi": qty_3m,
            "lstm_6m_wqi": qty_6m,
            "lstm_1y_wqi": qty_1y,
            "gw_depth_mbgl": round(gw_d_now, 2),
            "gw_extraction_pct": round(gw_ext_now, 1),
            "gw_recharge_mm": round(float(r["gw_recharge_mm"]), 2),
            "gw_yoy_chg_m": round(float(r["gw_yoy_chg_m"]), 2),
            "gw_status": str(r["gw_status"]),
            "gw_pred_1m": blend("gw", "1m", 4, 1.2, 26.0, 2),
            "gw_pred_2m": blend("gw", "2m", 5, 1.2, 26.0, 2),
            "gw_pred_6m": blend("gw", "6m", 6, 1.2, 26.0, 2),
            "gw_pred_1y": blend("gw", "1y", 7, 1.2, 26.0, 2),
            "reservoir_name": str(r["reservoir_name"]),
            "river_basin": str(r["river_basin"]),
            "res_capacity_tmc": round(float(r["res_capacity_tmc"]), 2),
            "res_storage_tmc": round(float(r["res_storage_tmc"]), 2),
            "res_storage_pct": round(res_now, 1),
            "reservoir_idx": round(res_now, 1),
            "res_yoy_chg_pct": round(float(r["res_yoy_chg_pct"]), 1),
            "res_status": str(r["res_status"]),
            "res_pred_1m": blend("res", "1m", 8, 2.0, 99.5, 1),
            "res_pred_2m": blend("res", "2m", 9, 2.0, 99.5, 1),
            "res_pred_6m": blend("res", "6m", 10, 2.0, 99.5, 1),
            "res_pred_1y": blend("res", "1y", 11, 2.0, 99.5, 1),
            "rainfall_mm": round(float(r["rainfall_mm"]), 1),
            "normal_rain_mm": round(float(r["normal_rain_mm"]), 1),
            "rain_departure_pct": round(dep_now, 1),
            "rain_6m_cum_mm": round(float(r["rain_6m_cum_mm"]), 1),
            "rain_12m_cum_mm": round(float(r["rain_12m_cum_mm"]), 1),
            "spi_6m_proxy": round(spi_now, 3),
            "temp_c": round(float(r["temp_c"]), 1),
            "evap_mm": round(float(r["evap_mm"]), 1),
            "rain_status": str(r["rain_status"]),
            "rain_pred_1m": blend("rain", "1m", 12, 0.0, 950.0, 1),
            "rain_pred_2m": blend("rain", "2m", 13, 0.0, 950.0, 1),
            "rain_pred_6m": blend("rain", "6m", 14, 0.0, 950.0, 1),
            "rain_pred_1y": blend("rain", "1y", 15, 0.0, 950.0, 1),
            "hydro_stress_index": round(float(r["hydro_stress_index"]), 1),
            "annual_10y": annual_summary_map.get(dk, []),
        }
        by_state.setdefault(st, []).append(item)

    payload = {
        "model_version": "AquaTwin-India-10Y-MultiModal-v5-WaterQuantity",
        "last_satellite_sync": live_stamp,
        "states_with_districts": list(by_state.keys()),
        "counts": {k: len(v) for k, v in by_state.items()},
        "by_state": by_state,
    }
    with open(os.path.join(ML_DIR, "state_districts.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    js_dist = "window.AQUATWIN_STATE_DISTRICTS = " + json.dumps(by_state, separators=(",", ":")) + ";"
    for p in (os.path.join(ROOT, "mobile-app", "districts_data.js"), os.path.join(ROOT, "mobile-app", "www", "districts_data.js")):
        with open(p, "w", encoding="utf-8") as f:
            f.write(js_dist)

    pred_path = os.path.join(ML_DIR, "ml_predictions.json")
    bundle = json.load(open(pred_path, encoding="utf-8"))
    bundle["state_districts"] = by_state
    for p in (
        pred_path,
        os.path.join(ROOT, "mobile-app", "ml_predictions.json"),
        os.path.join(ROOT, "mobile-app", "www", "ml_predictions.json"),
    ):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(bundle, f, indent=2)

    ml_js = "window.AQUATWIN_ML_DATA = " + json.dumps(bundle, separators=(",", ":")) + ";"
    for p in (os.path.join(ROOT, "mobile-app", "ml_data.js"), os.path.join(ROOT, "mobile-app", "www", "ml_data.js")):
        with open(p, "w", encoding="utf-8") as f:
            f.write(ml_js)

    # Update live district CSV packs cleanly
    all_rows = []
    for st_name, items in by_state.items():
        for it in items:
            all_rows.append({
                "state": st_name,
                "district": it["district"],
                "state_type": it["state_type"],
                "region": it["region"],
                "latitude": it["latitude"],
                "longitude": it["longitude"],
                "ndwi_mean": it["ndwi_mean"],
                "ndmi_proxy": it["ndmi_proxy"],
                "turbidity_index": it["turbidity_index"],
                "water_coverage_pct": it["water_coverage_pct"],
                "surface_water_pct": it["surface_water_pct"],
                "rainfall_mm": it["rainfall_mm"],
                "temp_c": it["temp_c"],
                "gw_depth_mbgl": it["gw_depth_mbgl"],
                "gw_extraction_pct": it["gw_extraction_pct"],
                "reservoir_name": it["reservoir_name"],
                "res_storage_pct": it["res_storage_pct"],
                "water_quantity_idx": it["water_quantity_idx"],
                "water_deficit_pct": it["water_deficit_pct"],
                "status": it["status"],
                "wqi_score": it["wqi_score"],
                "last_satellite_sync": it["last_satellite_sync"],
            })
    df_all = pd.DataFrame(all_rows)
    df_all.to_csv(os.path.join(ROOT, "data", "all_india_districts_live.csv"), index=False)
    df_all[df_all["state"] == "Telangana"].to_csv(os.path.join(ROOT, "data", "telangana_districts_live.csv"), index=False)
    df_all[df_all["state"] == "Andhra Pradesh"].to_csv(os.path.join(ROOT, "data", "andhra_pradesh_districts_live.csv"), index=False)

    # Compute runtime fingerprint for app.js EXPECTED_FP
    st_list = bundle.get("states") or []
    parts = sorted(
        f"{str(s.get('state') or s.get('district') or '').strip().lower()}:{int(float(s.get('xgb_wqi', 0)) * 10 + 0.5)}"
        for s in st_list
    )
    fp = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    print(f"[4/4] Updated {len(all_rows)} districts across JSON/JS/CSV bundles.")
    print(f"EXPECTED_FP = {fp}")


if __name__ == "__main__":
    update_state_csvs()
    print("[2/4] Retraining 10Y India Water Quantity XGBoost & Hybrid LSTM-GRU models...")
    train_india_10y_models.run_training()
    infer_districts_quantity()
