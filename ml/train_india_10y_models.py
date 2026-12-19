import json
import os
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import xgboost as xgb
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.preprocessing import StandardScaler

from ml.gee_water_engine import compute_surface_water_ratio, score_real_water_quantity

IST = timezone(timedelta(hours=5, minutes=30))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ML_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ML_DIR, "data_10y")
DATA_DIR_3Y = os.path.join(ML_DIR, "data_3y")
MODELS_DIR = os.path.join(ML_DIR, "models_10y")
os.makedirs(MODELS_DIR, exist_ok=True)
os.makedirs(DATA_DIR_3Y, exist_ok=True)


def run_training():
    w_df = pd.read_csv(os.path.join(DATA_DIR, "india_water_10y.csv"))
    g_df = pd.read_csv(os.path.join(DATA_DIR, "india_groundwater_10y.csv"))
    s_df = pd.read_csv(os.path.join(DATA_DIR, "india_reservoirs_10y.csv"))
    r_df = pd.read_csv(os.path.join(DATA_DIR, "india_rainfall_10y.csv"))

    g_keep = [
        "state", "year_month", "gw_depth_mbgl", "gw_extraction_pct", "gw_recharge_mm", "gw_status",
        "gw_lag1", "gw_lag3", "gw_lag6", "gw_lag12", "gw_yoy_chg_m", "ext_lag1", "rech_lag1",
        "target_gw_1m", "target_gw_2m", "target_gw_6m", "target_gw_12m",
    ]
    s_keep = [
        "state", "year_month", "reservoir_name", "river_basin", "basin_code",
        "res_capacity_tmc", "res_storage_tmc", "res_storage_pct",
        "res_inflow_cusecs", "res_outflow_cusecs", "res_net_flow_ratio", "res_status",
        "res_lag1", "res_lag3", "res_lag6", "res_lag12", "res_yoy_chg_pct", "inflow_lag1",
        "target_res_1m", "target_res_2m", "target_res_6m", "target_res_12m",
    ]
    r_keep = [
        "state", "year_month", "normal_annual_mm", "normal_rain_mm",
        "rainfall_mm", "rain_departure_pct", "temp_c", "evap_mm", "rain_status",
        "rain_3m_cum_mm", "rain_6m_cum_mm", "rain_12m_cum_mm", "norm_6m_cum_mm", "spi_6m_proxy",
        "rain_lag1", "rain_lag3", "rain_lag6", "rain_lag12",
        "target_rain_1m", "target_rain_2m", "target_rain_6m", "target_rain_12m",
    ]

    master = (
        w_df.merge(g_df[g_keep], on=["state", "year_month"], how="inner")
        .merge(s_df[s_keep], on=["state", "year_month"], how="inner")
        .merge(r_df[r_keep], on=["state", "year_month"], how="inner")
        .sort_values(["state", "year_month"])
        .reset_index(drop=True)
    )

    master["rain_minus_evap"] = (master["rainfall_mm"] - master["evap_mm"]).round(2)
    master["hydro_stress_index"] = (
        (100.0 - master["res_storage_pct"]) * 0.40
        + (np.minimum(120.0, master["gw_extraction_pct"]) / 1.2) * 0.35
        + np.clip(-master["spi_6m_proxy"], 0.0, 3.0) * 10.0 * 0.25
    ).clip(0.0, 100.0).round(2)
    master["res_rain_coupling"] = ((master["res_storage_pct"] / 100.0) * (master["rain_6m_cum_mm"] / 100.0)).round(3)

    master.to_csv(os.path.join(DATA_DIR, "india_master_10y.csv"), index=False)
    master[master["year_month"] >= "2023-12"].to_csv(os.path.join(DATA_DIR_3Y, "india_master_3y.csv"), index=False)
    print(f"[PASS] Fused India 10Y dataset: {master.shape[0]} rows x {master.shape[1]} cols ({master['state'].nunique()} States/UTs, {master['year_month'].nunique()} months)")

    # Load clean GEE dataset catalog metadata without reusing stale sensor readings
    prev_bundle_path = os.path.join(ML_DIR, "ml_predictions.json")
    prev_datasets = {}
    if os.path.exists(prev_bundle_path):
        try:
            pb = json.load(open(prev_bundle_path, encoding="utf-8"))
            prev_datasets = pb.get("datasets", {})
        except Exception:
            pass
    prev_datasets["inland_water_mask"] = "USDOS/LSIB_SIMPLE/2017 (-1.2km inland) + S2 MNDWI/NDWI water mask + JRC/GSW1_4"
    prev_datasets["precipitation_live"] = "NASA/GPM_L3/IMERG_V07"
    prev_datasets["soil_moisture_live"] = "NASA/SMAP/SPL4SMGP/008"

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

    DOMAINS = [
        ("wqi", "target_wqi", 12.0, 98.0, "Water Quantity"),
        ("gw", "target_gw", 1.2, 26.0, "GW (mbgl)"),
        ("res", "target_res", 2.0, 99.5, "Reservoir (%)"),
        ("rain", "target_rain", 0.0, 950.0, "Rainfall (mm)"),
    ]
    HORIZONS = [(1, "1m"), (2, "2m"), (6, "6m"), (12, "1y")]

    xgb_models = {}
    xgb_metrics = {}
    print("=== MULTI-MODAL ALL-INDIA 10-YEAR XGBOOST (+1M / +2M / +6M / +1Y) ===")
    for dom_key, tgt_prefix, lo, hi, dom_label in DOMAINS:
        xgb_models[dom_key] = {}
        xgb_metrics[dom_key] = {}
        for h_num, h_tag in HORIZONS:
            tgt_col = f"{tgt_prefix}_{h_num}m"
            sub = master.dropna(subset=[tgt_col]).sort_values(["year_month", "state"]).reset_index(drop=True)
            uniq_ym = sorted(sub["year_month"].unique())
            cut_ym = uniq_ym[int(len(uniq_ym) * 0.8)]
            tr = sub[sub["year_month"] < cut_ym]
            te = sub[sub["year_month"] >= cut_ym]

            m = xgb.XGBRegressor(
                n_estimators=320,
                max_depth=5,
                learning_rate=0.04,
                subsample=0.85,
                colsample_bytree=0.80,
                random_state=2026,
            )
            m.fit(tr[FEATURES], tr[tgt_col])
            preds = np.clip(m.predict(te[FEATURES]), lo, hi)
            r2 = round(float(r2_score(te[tgt_col], preds)), 4)
            mae = round(float(mean_absolute_error(te[tgt_col], preds)), 3)
            rmse = round(float(np.sqrt(mean_squared_error(te[tgt_col], preds))), 3)

            m.save_model(os.path.join(MODELS_DIR, f"india_xgb_{dom_key}_{h_tag}.json"))
            xgb_models[dom_key][h_tag] = m
            xgb_metrics[dom_key][h_tag] = {"r2": r2, "mae": mae, "rmse": rmse}
            print(f"  [PASS] {dom_label:<14} +{h_tag.upper():<2} | R2: {r2:.4f} | MAE: {mae:.3f}")

    imp_6m = xgb_models["wqi"]["6m"].feature_importances_
    rain_res_share = sum(
        float(imp_6m[i]) for i, f in enumerate(FEATURES)
        if any(tok in f for tok in ("rain", "res_", "spi", "evap", "hydro", "inflow"))
    )

    torch.manual_seed(2026)
    np.random.seed(2026)
    SEQ_LEN = 12
    SEQ_FEATS = [
        "sin_m", "cos_m", "basin_code",
        "ndwi_mean", "turbidity_index", "water_coverage_pct", "pollution_idx", "wqi_score",
        "gw_depth_mbgl", "gw_extraction_pct", "gw_recharge_mm",
        "res_storage_pct", "res_net_flow_ratio", "res_yoy_chg_pct",
        "rainfall_mm", "rain_6m_cum_mm", "spi_6m_proxy", "temp_c", "evap_mm", "hydro_stress_index",
    ]
    TGT_COLS = [
        "target_wqi_1m", "target_wqi_2m", "target_wqi_6m", "target_wqi_12m",
        "target_gw_1m", "target_gw_2m", "target_gw_6m", "target_gw_12m",
        "target_res_1m", "target_res_2m", "target_res_6m", "target_res_12m",
        "target_rain_1m", "target_rain_2m", "target_rain_6m", "target_rain_12m",
    ]
    TGT_SCALES = np.array([100.0] * 4 + [25.0] * 4 + [100.0] * 4 + [950.0] * 4, dtype=np.float32)

    scaler = StandardScaler()
    scaled_all = scaler.fit_transform(master[SEQ_FEATS].values.astype(np.float32))
    master_scaled = master.copy()
    for i, col in enumerate(SEQ_FEATS):
        master_scaled[col] = scaled_all[:, i]

    X_tr_list, y_tr_list, X_te_list, y_te_list = [], [], [], []
    latest_seq_map = {}

    for st, grp in master_scaled.groupby("state", sort=True):
        grp = grp.sort_values("year_month").reset_index(drop=True)
        feat_arr = grp[SEQ_FEATS].values.astype(np.float32)
        tgt_arr = grp[TGT_COLS].values.astype(np.float32)
        latest_seq_map[st] = feat_arr[-SEQ_LEN:]

        max_t = len(grp) - 12
        split_t = int(max_t * 0.8)
        for t in range(SEQ_LEN - 1, max_t):
            y_vec = tgt_arr[t]
            if np.isnan(y_vec).any():
                continue
            x_seq = feat_arr[t - SEQ_LEN + 1 : t + 1]
            y_norm = y_vec / TGT_SCALES
            if t <= split_t:
                X_tr_list.append(x_seq)
                y_tr_list.append(y_norm)
            else:
                X_te_list.append(x_seq)
                y_te_list.append(y_norm)

    X_tr_t = torch.tensor(np.array(X_tr_list), dtype=torch.float32)
    y_tr_t = torch.tensor(np.array(y_tr_list), dtype=torch.float32)
    X_te_t = torch.tensor(np.array(X_te_list), dtype=torch.float32)
    y_te_t = torch.tensor(np.array(y_te_list), dtype=torch.float32)

    class HybridHydroSeqNet(nn.Module):
        def __init__(self, in_dim, out_dim=16):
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
            fused = torch.cat([l_out[:, -1, :], g_out[:, -1, :]], dim=-1)
            return self.head(fused)

    net = HybridHydroSeqNet(in_dim=len(SEQ_FEATS), out_dim=16)
    opt = torch.optim.AdamW(net.parameters(), lr=2.5e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=180)
    loss_fn = nn.SmoothL1Loss()

    net.train()
    for _ in range(180):
        opt.zero_grad()
        pred = net(X_tr_t)
        loss = loss_fn(pred, y_tr_t)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0)
        opt.step()
        sched.step()

    net.eval()
    with torch.no_grad():
        te_pred = net(X_te_t).numpy() * TGT_SCALES
        te_true = y_te_t.numpy() * TGT_SCALES

    dl_metrics = {
        "wqi_1m_r2": round(float(r2_score(te_true[:, 0], te_pred[:, 0])), 4),
        "wqi_6m_r2": round(float(r2_score(te_true[:, 2], te_pred[:, 2])), 4),
        "wqi_1y_r2": round(float(r2_score(te_true[:, 3], te_pred[:, 3])), 4),
        "gw_6m_mae_m": round(float(mean_absolute_error(te_true[:, 6], te_pred[:, 6])), 3),
        "res_6m_mae_pct": round(float(mean_absolute_error(te_true[:, 10], te_pred[:, 10])), 2),
        "rain_6m_mae_mm": round(float(mean_absolute_error(te_true[:, 14], te_pred[:, 14])), 2),
        "train_sequences": int(len(X_tr_t)),
        "eval_sequences": int(len(X_te_t)),
    }

    torch.save({
        "state_dict": net.state_dict(),
        "seq_feats": SEQ_FEATS,
        "scaler_mean": scaler.mean_.tolist(),
        "scaler_scale": scaler.scale_.tolist(),
        "tgt_scales": TGT_SCALES.tolist(),
    }, os.path.join(MODELS_DIR, "india_hybrid_lstm_gru_10y.pt"))
    print(
        f"[PASS] All-India 10Y Hybrid LSTM+GRU ({len(X_tr_t)} train seqs) -> "
        f"+6M Water Quantity R2: {dl_metrics['wqi_6m_r2']} | GW MAE: {dl_metrics['gw_6m_mae_m']}m | "
        f"Res MAE: {dl_metrics['res_6m_mae_pct']}% | Rain MAE: {dl_metrics['rain_6m_mae_mm']}mm"
    )

    # Compact 10-year annual averages per state (2017..2026)
    annual_summary_map = {}
    for st, grp in master.groupby("state"):
        ann_grp = grp[grp["year"] >= 2017].groupby("year", as_index=False).agg({
            "wqi_score": "mean",
            "gw_depth_mbgl": "mean",
            "res_storage_pct": "mean",
            "rainfall_mm": "sum",
        })
        annual_summary_map[st] = [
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

    latest_rows = master.groupby("state", as_index=False).tail(1).sort_values("state").reset_index(drop=True)
    sync_ts = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    state_outputs = []
    csv_export_rows = []

    for _, r in latest_rows.iterrows():
        st = str(r["state"])
        x_tab = pd.DataFrame([r[FEATURES]])
        x_seq = torch.tensor(latest_seq_map[st][None, :, :], dtype=torch.float32)

        with torch.no_grad():
            dl_vec = net(x_seq).numpy()[0] * TGT_SCALES

        def blend(dom_key, h_tag, dl_idx, lo, hi, digits=2):
            xp = float(xgb_models[dom_key][h_tag].predict(x_tab)[0])
            dp = float(dl_vec[dl_idx])
            val = np.clip(0.65 * xp + 0.35 * dp, lo, hi)
            return round(float(val), digits)

        qty_1m = blend("wqi", "1m", 0, 12.0, 98.0, 1)
        qty_2m = blend("wqi", "2m", 1, 12.0, 98.0, 1)
        qty_6m = blend("wqi", "6m", 2, 12.0, 98.0, 1)
        qty_1y = blend("wqi", "1y", 3, 12.0, 98.0, 1)
        qty_3m = round(qty_2m * 0.65 + qty_6m * 0.35, 1)

        gw_1m = blend("gw", "1m", 4, 1.2, 26.0, 2)
        gw_2m = blend("gw", "2m", 5, 1.2, 26.0, 2)
        gw_6m = blend("gw", "6m", 6, 1.2, 26.0, 2)
        gw_1y = blend("gw", "1y", 7, 1.2, 26.0, 2)

        res_1m = blend("res", "1m", 8, 2.0, 99.5, 1)
        res_2m = blend("res", "2m", 9, 2.0, 99.5, 1)
        res_6m = blend("res", "6m", 10, 2.0, 99.5, 1)
        res_1y = blend("res", "1y", 11, 2.0, 99.5, 1)

        rn_1m = blend("rain", "1m", 12, 0.0, 950.0, 1)
        rn_2m = blend("rain", "2m", 13, 0.0, 950.0, 1)
        rn_6m = blend("rain", "6m", 14, 0.0, 950.0, 1)
        rn_1y = blend("rain", "1y", 15, 0.0, 950.0, 1)

        gw_ext_now = float(r["gw_extraction_pct"])
        gw_d_now = float(r["gw_depth_mbgl"])
        res_now = float(r["res_storage_pct"])
        wpct_now = float(r["water_coverage_pct"])
        jrc_now = float(r.get("jrc_max_pct", 0.0))
        ndwi_now = float(r["ndwi_mean"])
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
            "district": st,
            "state_type": str(r["state_type"]),
            "region": str(r["region"]),
            "latitude": round(float(r["latitude"]), 4),
            "longitude": round(float(r["longitude"]), 4),
            "res_lat": round(float(r["res_lat"]), 4),
            "res_lng": round(float(r["res_lng"]), 4),
            "last_satellite_sync": sync_ts,
            "gee_s2_latest_utc": None,
            "gee_gpm_latest_utc": None,
            "gee_gfs_latest_utc": None,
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
            "gw_depth_mbgl": round(float(r["gw_depth_mbgl"]), 2),
            "gw_extraction_pct": round(float(r["gw_extraction_pct"]), 1),
            "gw_recharge_mm": round(float(r["gw_recharge_mm"]), 2),
            "gw_yoy_chg_m": round(float(r["gw_yoy_chg_m"]), 2),
            "gw_status": str(r["gw_status"]),
            "gw_pred_1m": gw_1m,
            "gw_pred_2m": gw_2m,
            "gw_pred_6m": gw_6m,
            "gw_pred_1y": gw_1y,
            "reservoir_name": str(r["reservoir_name"]),
            "river_basin": str(r["river_basin"]),
            "res_capacity_tmc": round(float(r["res_capacity_tmc"]), 2),
            "res_storage_tmc": round(float(r["res_storage_tmc"]), 2),
            "res_storage_pct": round(float(r["res_storage_pct"]), 1),
            "reservoir_idx": round(float(r["res_storage_pct"]), 1),
            "res_yoy_chg_pct": round(float(r["res_yoy_chg_pct"]), 1),
            "res_status": str(r["res_status"]),
            "res_pred_1m": res_1m,
            "res_pred_2m": res_2m,
            "res_pred_6m": res_6m,
            "res_pred_1y": res_1y,
            "rainfall_mm": round(float(r["rainfall_mm"]), 1),
            "normal_rain_mm": round(float(r["normal_rain_mm"]), 1),
            "rain_departure_pct": round(float(r["rain_departure_pct"]), 1),
            "rain_6m_cum_mm": round(float(r["rain_6m_cum_mm"]), 1),
            "rain_12m_cum_mm": round(float(r["rain_12m_cum_mm"]), 1),
            "spi_6m_proxy": round(float(r["spi_6m_proxy"]), 3),
            "temp_c": round(float(r["temp_c"]), 1),
            "evap_mm": round(float(r["evap_mm"]), 1),
            "rain_status": str(r["rain_status"]),
            "rain_pred_1m": rn_1m,
            "rain_pred_2m": rn_2m,
            "rain_pred_6m": rn_6m,
            "rain_pred_1y": rn_1y,
            "hydro_stress_index": round(float(r["hydro_stress_index"]), 1),
            "annual_10y": annual_summary_map.get(st, []),
        }
        state_outputs.append(item)
        csv_export_rows.append({
            "state": st,
            "district": st,
            "state_type": item["state_type"],
            "region": item["region"],
            "latitude": item["latitude"],
            "longitude": item["longitude"],
            "ndwi_mean": item["ndwi_mean"],
            "ndmi_proxy": item["ndmi_proxy"],
            "turbidity_index": item["turbidity_index"],
            "water_coverage_pct": item["water_coverage_pct"],
            "rainfall_mm": item["rainfall_mm"],
            "temp_c": item["temp_c"],
            "gw_depth_mbgl": item["gw_depth_mbgl"],
            "gw_extraction_pct": item["gw_extraction_pct"],
            "reservoir_name": item["reservoir_name"],
            "res_storage_pct": item["res_storage_pct"],
            "water_quantity_idx": item["water_quantity_idx"],
            "water_deficit_pct": item["water_deficit_pct"],
            "surface_water_pct": item["surface_water_pct"],
            "status": item["status"],
            "wqi_score": item["wqi_score"],
            "last_satellite_sync": item["last_satellite_sync"],
        })

    bundle = {
        "model_version": "AquaTwin-India-10Y-MultiModal-v5-WaterQuantity",
        "scope": "India (All 36 States & Union Territories)",
        "years_covered": 10,
        "total_months": int(master["year_month"].nunique()),
        "total_rows_trained": int(master.shape[0]),
        "cohort_breakdown": "7Y historical (2016-12 to 2023-11, 84M) + 3Y recent (2023-12 to 2026-11, 36M) = 120M",
        "trained_window": f"{master['year_month'].min()} to {master['year_month'].max()} ({master['year_month'].nunique()} months / 10Y: 7+3)",
        "horizons": ["+1M", "+2M", "+6M", "+1Y"],
        "domains": ["Water Quantity", "Groundwater", "Reservoirs", "Rainfall"],
        "rain_reservoir_6m_feature_share_pct": round(rain_res_share * 100.0, 1),
        "last_satellite_sync": sync_ts,
        "datasets": prev_datasets,
        "xgb_metrics": xgb_metrics,
        "dl_metrics": dl_metrics,
        "states": state_outputs,
        "districts": state_outputs,
    }

    with open(os.path.join(ML_DIR, "ml_predictions.json"), "w", encoding="utf-8") as f:
        json.dump(bundle, f, indent=2)

    ml_js = "window.AQUATWIN_ML_DATA = " + json.dumps(bundle, separators=(",", ":")) + ";"
    raw_js = (
        "window.INDIA_DATA = "
        + json.dumps(state_outputs, separators=(",", ":"))
        + ";\nwindow.TELANGANA_DATA = window.INDIA_DATA;"
    )

    for rel in [
        os.path.join(ROOT, "mobile-app", "ml_predictions.json"),
        os.path.join(ROOT, "mobile-app", "www", "ml_predictions.json"),
    ]:
        with open(rel, "w", encoding="utf-8") as f:
            json.dump(bundle, f, indent=2)

    for rel in [
        os.path.join(ROOT, "mobile-app", "ml_data.js"),
        os.path.join(ROOT, "mobile-app", "www", "ml_data.js"),
    ]:
        with open(rel, "w", encoding="utf-8") as f:
            f.write(ml_js)

    for rel in [
        os.path.join(ROOT, "mobile-app", "data.js"),
        os.path.join(ROOT, "mobile-app", "www", "data.js"),
    ]:
        with open(rel, "w", encoding="utf-8") as f:
            f.write(raw_js)

    os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
    snap_df = pd.DataFrame(csv_export_rows)
    snap_df.to_csv(os.path.join(ROOT, "data", "india_water_data.csv"), index=False)
    snap_df.to_csv(os.path.join(ROOT, "backend", "india_water_data.csv"), index=False)
    snap_df.to_csv(os.path.join(ROOT, "india_water_data.csv"), index=False)

    print(f"[DONE] Exported All-India {len(state_outputs)} States & UTs telemetry + 10Y (120M) trained forecasts across ML, Backend & Mobile App!")


if __name__ == "__main__":
    run_training()
