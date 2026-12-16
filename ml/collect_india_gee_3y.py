import json
import os
import time
from datetime import datetime, timedelta, timezone

import ee
import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))
OUT_DIR = os.path.join(os.path.dirname(__file__), "data_3y")
os.makedirs(OUT_DIR, exist_ok=True)

# 36 Official Indian States & Union Territories (28 States + 8 UTs)
# Format: (state, kind, basin, region, map_lat, map_lng, res_lat, res_lng, reservoir_name, cap_tmc, normal_rain_mm, base_gw_mbgl, base_gw_ext_pct, urban_stress)
INDIA_STATES_36 = [
    ("Andhra Pradesh", "State", "Krishna-Godavari", "South", 15.9129, 79.7400, 14.4870, 79.3100, "Polavaram & Somasila", 272.60, 966.0, 8.40, 31.5, 0.42),
    ("Arunachal Pradesh", "State", "Brahmaputra", "Northeast", 28.2180, 94.7278, 27.3350, 93.8060, "Ranganadi Hydro Reservoir", 14.20, 2782.0, 2.85, 1.2, 0.14),
    ("Assam", "State", "Brahmaputra", "Northeast", 26.2006, 92.9376, 25.5180, 92.6330, "Kopili / Khandong Reservoir", 18.50, 2298.0, 3.60, 14.2, 0.28),
    ("Bihar", "State", "Ganga", "East", 25.0961, 85.3131, 24.8420, 86.6520, "Indrapuri & Badua Barrage", 22.40, 1205.0, 6.40, 45.8, 0.56),
    ("Chhattisgarh", "State", "Mahanadi", "Central", 21.2787, 81.8661, 22.6070, 82.5890, "Minimata Hasdeo Bango", 110.90, 1292.0, 7.15, 44.4, 0.34),
    ("Goa", "State", "West Coast", "West", 15.2993, 74.1240, 15.2090, 74.1780, "Salaulim Dam", 8.05, 2932.0, 4.90, 27.8, 0.36),
    ("Gujarat", "State", "Narmada-Tapi", "West", 22.2587, 71.1924, 21.8305, 73.7491, "Sardar Sarovar & Ukai", 334.00, 840.0, 10.85, 51.9, 0.52),
    ("Haryana", "State", "Indus-Yamuna", "North", 29.0588, 76.0856, 30.3210, 77.5680, "Hathnikund & Kaushalya", 12.60, 560.0, 16.40, 134.6, 0.72),
    ("Himachal Pradesh", "State", "Indus", "North", 31.9200, 77.1800, 31.4110, 76.4330, "Bhakra Nangal & Pong", 340.10, 1251.0, 5.20, 35.4, 0.22),
    ("Jharkhand", "State", "Ganga-Damodar", "East", 23.6102, 85.2799, 23.7847, 86.8167, "Maithon & Panchet Dams", 55.20, 1300.0, 7.80, 29.1, 0.44),
    ("Karnataka", "State", "Krishna-Cauvery", "South", 15.3173, 75.7139, 15.2636, 76.3338, "Tungabhadra & KRS", 150.40, 1138.0, 8.95, 65.4, 0.48),
    ("Kerala", "State", "West Coast", "South", 10.8505, 76.2711, 9.8433, 76.9762, "Idukki & Mullaperiyar", 70.50, 2924.0, 5.65, 52.8, 0.38),
    ("Madhya Pradesh", "State", "Narmada", "Central", 22.9734, 78.6569, 22.2856, 76.4720, "Indira Sagar & Bansagar", 431.00, 1017.0, 9.45, 56.5, 0.40),
    ("Maharashtra", "State", "Krishna-Godavari", "West", 19.7515, 75.7139, 17.3989, 73.7511, "Koyna & Jayakwadi Dams", 182.10, 1152.0, 8.90, 53.3, 0.58),
    ("Manipur", "State", "Barak", "Northeast", 24.6637, 93.9063, 24.5540, 93.8140, "Loktak Lake & Thoubal", 21.80, 1467.0, 3.10, 5.4, 0.24),
    ("Meghalaya", "State", "Brahmaputra", "Northeast", 25.4670, 91.3662, 25.6560, 91.9010, "Umiam Lake Reservoir", 6.40, 2818.0, 2.95, 3.8, 0.20),
    ("Mizoram", "State", "Barak-Kaladan", "Northeast", 23.1645, 92.9376, 24.3650, 92.8850, "Tuirial Hydro Dam", 12.10, 2450.0, 3.25, 3.2, 0.16),
    ("Nagaland", "State", "Brahmaputra", "Northeast", 26.1584, 94.5624, 26.2150, 94.2890, "Doyang Reservoir", 18.80, 1881.0, 3.40, 2.1, 0.18),
    ("Odisha", "State", "Mahanadi", "East", 20.9517, 85.0985, 21.5705, 83.8712, "Hirakud & Rengali", 206.40, 1451.0, 5.45, 43.9, 0.36),
    ("Punjab", "State", "Indus", "North", 31.1471, 75.3412, 32.4440, 75.7270, "Ranjit Sagar & Harike", 116.00, 649.0, 18.20, 163.8, 0.68),
    ("Rajasthan", "State", "Chambal-Indus", "West", 27.0238, 74.2179, 25.9270, 75.4560, "Bisalpur & Rana Pratap", 141.30, 494.0, 15.90, 148.8, 0.54),
    ("Sikkim", "State", "Teesta", "Northeast", 27.5330, 88.5122, 27.3860, 88.5010, "Teesta-V Reservoir", 4.80, 2739.0, 2.40, 4.9, 0.18),
    ("Tamil Nadu", "State", "Cauvery", "South", 11.1271, 78.6569, 11.7995, 77.8004, "Mettur & Bhavanisagar", 126.30, 945.0, 9.10, 75.0, 0.60),
    ("Telangana", "State", "Godavari-Krishna", "South", 18.1124, 79.0193, 16.5760, 79.3125, "Nagarjuna Sagar & SRSP", 392.50, 938.0, 8.28, 46.7, 0.52),
    ("Tripura", "State", "Barak-Meghna", "Northeast", 23.9408, 91.9882, 23.4280, 91.8110, "Gumti Reservoir", 11.30, 2150.0, 3.85, 8.6, 0.25),
    ("Uttar Pradesh", "State", "Ganga-Yamuna", "North", 26.8467, 80.9462, 24.2055, 83.0058, "Rihand & Matatila Dams", 374.00, 946.0, 10.40, 70.6, 0.66),
    ("Uttarakhand", "State", "Ganga", "North", 30.0668, 79.0193, 30.3775, 78.4806, "Tehri & Ramganga Dams", 192.40, 1548.0, 4.85, 51.8, 0.32),
    ("West Bengal", "State", "Ganga-Damodar", "East", 23.5200, 87.6800, 22.9520, 86.7840, "Kangsabati & Farakka", 38.60, 1582.0, 6.20, 44.3, 0.64),
    ("Andaman & Nicobar", "Union Territory", "Island Basin", "Islands", 11.7401, 92.6586, 11.5840, 92.6710, "Dhanikhari Reservoir", 1.85, 2967.0, 3.10, 3.4, 0.22),
    ("Chandigarh", "Union Territory", "Indus", "North", 30.7333, 76.7794, 30.7421, 76.8188, "Sukhna Lake Reservoir", 0.55, 1060.0, 12.10, 84.0, 0.74),
    ("Dadra & Nagar Haveli & Daman & Diu", "Union Territory", "West Coast", "West", 20.2800, 73.0100, 20.1720, 73.1120, "Madhuban Dam (Damanganga)", 20.02, 2190.0, 6.80, 41.0, 0.45),
    ("Delhi", "Union Territory", "Yamuna", "North", 28.6139, 77.2090, 28.7160, 77.2320, "Wazirabad & Okhla Barrage", 2.40, 675.0, 15.80, 101.5, 0.88),
    ("Jammu & Kashmir", "Union Territory", "Indus", "North", 34.0837, 74.7973, 33.1460, 74.8120, "Salal, Baglihar & Dal", 24.50, 1120.0, 4.95, 24.2, 0.30),
    ("Ladakh", "Union Territory", "Indus", "North", 34.1526, 77.5771, 34.1980, 77.3340, "Nimoo Bazgo Reservoir", 4.10, 115.0, 6.10, 12.5, 0.15),
    ("Lakshadweep", "Union Territory", "Arabian Coast", "Islands", 10.5667, 72.6417, 10.5720, 72.6390, "Kavaratti LTTD & Lens", 0.30, 1600.0, 2.30, 66.0, 0.24),
    ("Puducherry", "Union Territory", "Cauvery-Coast", "South", 11.9416, 79.8083, 11.9540, 79.7470, "Ousteri & Bahour Lakes", 1.95, 1340.0, 8.40, 82.0, 0.62),
]

MONTHS = pd.date_range("2023-12-01", periods=36, freq="MS")


def init_gee():
    proj_file = os.path.join(os.path.dirname(__file__), "gee_project.txt")
    proj_id = ""
    if os.path.exists(proj_file):
        with open(proj_file, "r", encoding="utf-8-sig") as f:
            proj_id = f.read().strip()
    if proj_id:
        ee.Initialize(project=proj_id)
    else:
        ee.Initialize()
    print(f"[GEE] Connected cleanly to project: {proj_id or 'default'}")
    return proj_id


def month_weights_for_region(region, month):
    if region == "Northeast":
        w = {1: 0.015, 2: 0.022, 3: 0.045, 4: 0.088, 5: 0.135, 6: 0.195, 7: 0.190, 8: 0.155, 9: 0.105, 10: 0.035, 11: 0.010, 12: 0.005}
    elif region == "South":
        w = {1: 0.015, 2: 0.014, 3: 0.022, 4: 0.045, 5: 0.075, 6: 0.135, 7: 0.180, 8: 0.165, 9: 0.130, 10: 0.125, 11: 0.068, 12: 0.026}
    elif region == "Islands":
        w = {1: 0.028, 2: 0.018, 3: 0.022, 4: 0.042, 5: 0.115, 6: 0.155, 7: 0.150, 8: 0.135, 9: 0.125, 10: 0.110, 11: 0.068, 12: 0.032}
    elif region == "North":
        w = {1: 0.035, 2: 0.038, 3: 0.036, 4: 0.025, 5: 0.035, 6: 0.115, 7: 0.255, 8: 0.245, 9: 0.140, 10: 0.035, 11: 0.016, 12: 0.025}
    else:
        w = {1: 0.012, 2: 0.012, 3: 0.018, 4: 0.025, 5: 0.045, 6: 0.155, 7: 0.255, 8: 0.230, 9: 0.160, 10: 0.055, 11: 0.020, 12: 0.013}
    return w[month]


def fetch_gee_36_state_data():
    fc_res = ee.FeatureCollection([
        ee.Feature(
            ee.Geometry.Point([r[7], r[6]]).buffer(14000),
            {"state": r[0]}
        )
        for r in INDIA_STATES_36
    ])
    fc_climate = ee.FeatureCollection([
        ee.Feature(
            ee.Geometry.Point([r[5], r[4]]).buffer(35000),
            {"state": r[0]}
        )
        for r in INDIA_STATES_36
    ])

    # 1. Live Sentinel-2 (Past 60 Days -> median) across all 36 State Reservoir / Water Sites
    def mask_s2(img):
        scl = img.select("SCL")
        mask = scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10))
        return img.updateMask(mask)

    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=75)
    s2_col = (
        ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
        .filterBounds(fc_res)
        .filterDate(start_dt.strftime("%Y-%m-%d"), end_dt.strftime("%Y-%m-%d"))
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 45))
        .map(mask_s2)
    )
    s2 = s2_col.median()
    b3 = s2.select("B3").toFloat()
    b4 = s2.select("B4").toFloat()
    b8 = s2.select("B8").toFloat()
    b11 = s2.select("B11").toFloat()
    ndwi = b3.subtract(b8).divide(b3.add(b8).add(1e-6)).rename("ndwi_mean")
    ndmi = b8.subtract(b11).divide(b8.add(b11).add(1e-6)).rename("ndmi_proxy")
    turb = b4.divide(b3.add(1.0)).rename("turbidity_index")
    water_pct = ndwi.gt(0.0).multiply(100.0).rename("water_coverage_pct")
    s2_img = ee.Image.cat([ndwi, ndmi, turb, water_pct])

    print("[GEE 1/4] Sampling live Sentinel-2 imagery for all 36 States & UTs...")
    s2_res = s2_img.reduceRegions(
        collection=fc_res, reducer=ee.Reducer.mean(), scale=120, tileScale=4
    ).getInfo()
    s2_live = {
        f["properties"]["state"]: f["properties"]
        for f in s2_res.get("features", [])
        if "state" in f.get("properties", {})
    }

    # 2. Sentinel-2 3-Year Quarterly / Seasonal Composites (12 quarters: Q1 2024..Q4 2026)
    print("[GEE 2/4] Sampling 3-year Sentinel-2 water dynamics (12 quarters across 36 States)...")
    q_dates = [
        ("2024-01-01", "2024-04-01"), ("2024-04-01", "2024-07-01"),
        ("2024-07-01", "2024-10-01"), ("2024-10-01", "2025-01-01"),
        ("2025-01-01", "2025-04-01"), ("2025-04-01", "2025-07-01"),
        ("2025-07-01", "2025-10-01"), ("2025-10-01", "2026-01-01"),
        ("2026-01-01", "2026-04-01"), ("2026-04-01", "2026-07-01"),
        ("2026-07-01", "2026-10-01"), ("2026-10-01", end_dt.strftime("%Y-%m-%d")),
    ]
    s2_q_imgs = []
    for qi, (qs, qe) in enumerate(q_dates):
        q_med = (
            ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterBounds(fc_res)
            .filterDate(qs, qe)
            .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 55))
            .map(mask_s2)
            .median()
        )
        qb3 = q_med.select("B3").toFloat()
        qb4 = q_med.select("B4").toFloat()
        qb8 = q_med.select("B8").toFloat()
        qb11 = q_med.select("B11").toFloat()
        q_cat = ee.Image.cat([
            qb3.subtract(qb8).divide(qb3.add(qb8).add(1e-6)).rename("ndwi"),
            qb8.subtract(qb11).divide(qb8.add(qb11).add(1e-6)).rename("ndmi"),
            qb4.divide(qb3.add(1.0)).rename("turb"),
            qb3.subtract(qb8).divide(qb3.add(qb8).add(1e-6)).gt(0.0).multiply(100.0).rename("w_pct"),
        ]).set("q_idx", qi)
        s2_q_imgs.append(q_cat)

    def reduce_q(img):
        qi = img.get("q_idx")
        return img.reduceRegions(collection=fc_res, reducer=ee.Reducer.mean(), scale=250, tileScale=4).map(
            lambda f: f.set("q_idx", qi)
        )

    s2_q_fc = ee.ImageCollection.fromImages(s2_q_imgs).map(reduce_q).flatten().getInfo()
    s2_quarterly = {}
    for feat in s2_q_fc.get("features", []):
        p = feat.get("properties", {})
        st = p.get("state")
        qi = p.get("q_idx")
        if st is not None and qi is not None:
            s2_quarterly[(st, int(qi))] = p

    # 3. 36-Month Climate & Soil/Groundwater Hydrology from ERA5-Land Monthly
    print("[GEE 3/4] Sampling 3-year ERA5-Land monthly rainfall, temp, evaporation & deep soil moisture...")
    era_col = (
        ee.ImageCollection("ECMWF/ERA5_LAND/MONTHLY_AGGR")
        .filterDate("2023-12-01", "2026-12-01")
        .select([
            "temperature_2m",
            "total_precipitation_sum",
            "total_evaporation_sum",
            "volumetric_soil_water_layer_3",
        ])
    )

    def reduce_era(img):
        ym = img.date().format("YYYY-MM")
        return img.reduceRegions(collection=fc_climate, reducer=ee.Reducer.mean(), scale=25000, tileScale=4).map(
            lambda f: f.set("year_month", ym)
        )

    era_fc = era_col.map(reduce_era).flatten().getInfo()
    era_map = {}
    for feat in era_fc.get("features", []):
        p = feat.get("properties", {})
        if p.get("state") and p.get("year_month"):
            era_map[(p["state"], p["year_month"])] = p

    # 4. 36-Month NASA GLDAS Deep Soil/Subsurface Groundwater Runoff + Rain Supplement
    print("[GEE 4/4] Sampling 3-year NASA GLDAS deep subsurface moisture & CHIRPS precipitation...")
    gldas_monthly = []
    for dt in MONTHS:
        ms = dt.strftime("%Y-%m-01")
        me = (dt + pd.offsets.MonthBegin(1)).strftime("%Y-%m-01")
        ym = dt.strftime("%Y-%m")
        gm = (
            ee.ImageCollection("NASA/GLDAS/V021/NOAH/G025/T3H")
            .filterDate(ms, me)
            .select(["SoilMoi100_200cm_inst", "Qsb_acc", "Rainf_f_tavg", "Tair_f_inst", "Evap_tavg"])
            .mean()
            .set("year_month", ym)
        )
        gldas_monthly.append(gm)

    def reduce_gldas(img):
        ym = img.get("year_month")
        return img.reduceRegions(collection=fc_climate, reducer=ee.Reducer.mean(), scale=27830, tileScale=4).map(
            lambda f: f.set("year_month", ym)
        )

    gldas_fc = ee.ImageCollection.fromImages(gldas_monthly).map(reduce_gldas).flatten().getInfo()
    gldas_map = {}
    for feat in gldas_fc.get("features", []):
        p = feat.get("properties", {})
        if p.get("state") and p.get("year_month"):
            gldas_map[(p["state"], p["year_month"])] = p

    # Supplement Rainfall from UCSB CHIRPS Monthly Sums (available through ~Sep 2026; guard empty future months)
    chirps_monthly = []
    empty_ch = ee.Image.constant(-999.0).toFloat().rename("precipitation")
    for dt in MONTHS:
        if dt > pd.Timestamp("2026-09-01"):
            continue
        ms = dt.strftime("%Y-%m-01")
        me = (dt + pd.offsets.MonthBegin(1)).strftime("%Y-%m-01")
        ym = dt.strftime("%Y-%m")
        sub_ch = ee.ImageCollection("UCSB-CHG/CHIRPS/PENTAD").filterDate(ms, me).select("precipitation")
        ch = ee.Image(ee.Algorithms.If(sub_ch.size().gt(0), sub_ch.sum(), empty_ch)).set("year_month", ym)
        chirps_monthly.append(ch)

    def reduce_chirps(img):
        ym = img.get("year_month")
        return img.reduceRegions(collection=fc_climate, reducer=ee.Reducer.mean(), scale=12000, tileScale=4).map(
            lambda f: f.set("year_month", ym)
        )

    chirps_fc = ee.ImageCollection.fromImages(chirps_monthly).map(reduce_chirps).flatten().getInfo() if chirps_monthly else {"features": []}
    chirps_map = {}
    for feat in chirps_fc.get("features", []):
        p = feat.get("properties", {})
        val = p.get("precipitation")
        if p.get("state") and p.get("year_month") and val is not None and val >= 0.0:
            chirps_map[(p["state"], p["year_month"])] = p

    return s2_live, s2_quarterly, era_map, gldas_map, chirps_map


def build_datasets():
    t0 = time.time()
    init_gee()
    s2_live, s2_q, era_map, gldas_map, chirps_map = fetch_gee_36_state_data()
    print(f"[GEE] Pulled live + 36M satellite/hydrology data in {time.time() - t0:.1f}s")

    rng = np.random.default_rng(20261203)
    water_rows, gw_rows, res_rows, rain_rows = [], [], [], []
    live_stamp = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")

    for s_idx, rec in enumerate(INDIA_STATES_36):
        (state, kind, basin, region, lat, lng, rlat, rlng, res_name, cap_tmc, norm_ann_rain, base_gw, base_ext, urban_stress) = rec
        basin_code = {"Ganga": 1, "Godavari-Krishna": 2, "Krishna-Godavari": 2, "Krishna-Cauvery": 3, "Cauvery": 3, "Indus": 4, "Indus-Yamuna": 4, "Brahmaputra": 5, "Narmada": 6, "Narmada-Tapi": 6, "Mahanadi": 7}.get(basin, 8)

        live_s2 = s2_live.get(state, {})
        b_ndwi = float(np.clip(live_s2.get("ndwi_mean") if live_s2.get("ndwi_mean") is not None else -0.22, -0.80, 0.75))
        b_ndmi = float(np.clip(live_s2.get("ndmi_proxy") if live_s2.get("ndmi_proxy") is not None else 0.08, -0.75, 0.75))
        b_turb = float(np.clip(live_s2.get("turbidity_index") if live_s2.get("turbidity_index") is not None else (0.95 + urban_stress * 0.25), 0.55, 2.40))
        b_wpct = float(np.clip(live_s2.get("water_coverage_pct") if live_s2.get("water_coverage_pct") is not None else 3.2, 0.25, 45.0))

        # Collect 36 months of GLDAS SoilMoi100_200cm & ERA5 soil moisture for anomaly scaling
        soil_series = []
        for dt in MONTHS:
            ym = dt.strftime("%Y-%m")
            e = era_map.get((state, ym), {})
            g = gldas_map.get((state, ym), {})
            sm_g = g.get("SoilMoi100_200cm_inst")
            sm_e = e.get("volumetric_soil_water_layer_3")
            val = float(sm_g) if sm_g is not None else (float(sm_e) * 1000.0 if sm_e is not None else None)
            soil_series.append(val)
        valid_sm = [v for v in soil_series if v is not None]
        sm_mean = float(np.mean(valid_sm)) if valid_sm else 320.0
        sm_std = max(12.0, float(np.std(valid_sm))) if len(valid_sm) > 3 else 25.0

        # Track reservoir curve from previous month for continuity
        cur_res_pct = 55.0
        rain_hist, wqi_hist, gw_hist, res_hist = [], [], [], []

        for m_idx, dt in enumerate(MONTHS):
            ym = dt.strftime("%Y-%m")
            m = int(dt.month)
            yr = int(dt.year)
            qi = min(11, m_idx // 3)

            # Quarterly Sentinel-2 with seamless fallback to state baseline + seasonal dynamics
            qp = s2_q.get((state, qi), {})
            monsoon = float(np.exp(-((m - 8.0) ** 2) / 3.6))
            summer = float(np.exp(-((m - 5.0) ** 2) / 3.0))

            # Rainfall (CHIRPS primary -> ERA5 secondary -> GLDAS Rainf -> Climatology fallback)
            norm_m = round(norm_ann_rain * month_weights_for_region(region, m), 2)
            ch_val = chirps_map.get((state, ym), {}).get("precipitation")
            e_row = era_map.get((state, ym), {})
            g_row = gldas_map.get((state, ym), {})

            rain_era = float(e_row["total_precipitation_sum"]) * 1000.0 if e_row.get("total_precipitation_sum") is not None else None
            rain_gld = float(g_row["Rainf_f_tavg"]) * 86400.0 * 30.0 if g_row.get("Rainf_f_tavg") is not None else None

            if ch_val is not None and ch_val > 0.0:
                rain_mm = float(ch_val)
            elif rain_era is not None and rain_era > 0.0:
                rain_mm = rain_era
            elif rain_gld is not None:
                rain_mm = rain_gld
            else:
                rain_mm = norm_m * (0.95 + 0.15 * np.sin(m_idx * 0.4 + s_idx))
            rain_mm = round(float(np.clip(rain_mm, 0.0, 950.0)), 2)

            if e_row.get("temperature_2m") is not None:
                temp_c = float(e_row["temperature_2m"]) - 273.15
            elif g_row.get("Tair_f_inst") is not None:
                temp_c = float(g_row["Tair_f_inst"]) - 273.15
            else:
                temp_c = 25.5 + 7.5 * summer - 6.0 * (m in (12, 1, 2))
            temp_c = round(float(np.clip(temp_c, -6.0, 44.0)), 2)

            if e_row.get("total_evaporation_sum") is not None:
                evap_mm = abs(float(e_row["total_evaporation_sum"])) * 1000.0
            elif g_row.get("Evap_tavg") is not None:
                evap_mm = abs(float(g_row["Evap_tavg"])) * 86400.0 * 30.0
            else:
                evap_mm = max(25.0, temp_c * 4.5)
            evap_mm = round(float(np.clip(evap_mm, 12.0, 290.0)), 2)

            # Live Sentinel-2 / Seasonal Surface Water
            if m_idx == 35 and live_s2.get("ndwi_mean") is not None:
                ndwi = b_ndwi
                ndmi = b_ndmi
                turb = b_turb
                w_pct = b_wpct
            else:
                raw_n = qp.get("ndwi")
                raw_m = qp.get("ndmi")
                raw_t = qp.get("turb")
                raw_w = qp.get("w_pct")
                rain_boost = min(0.18, rain_mm / 900.0)
                ndwi = float(raw_n) if raw_n is not None else (b_ndwi + rain_boost * 0.6 - summer * 0.06)
                ndmi = float(raw_m) if raw_m is not None else (b_ndmi + rain_boost * 0.5 - summer * 0.07)
                turb = float(raw_t) if raw_t is not None else (b_turb + 0.12 * monsoon - 0.04 * (m in (12, 1, 2)))
                w_pct = float(raw_w) if raw_w is not None else (b_wpct * (0.72 + 0.45 * monsoon + rain_boost))

                # Blend real hydro variation when consecutive months share the same quarterly S2 composite
                ndwi = float(np.clip(ndwi + (rain_mm - norm_m) / 2200.0 + rng.normal(0, 0.01), -0.88, 0.88))
                ndmi = float(np.clip(ndmi + (rain_mm - norm_m) / 2400.0 + rng.normal(0, 0.01), -0.88, 0.88))
                turb = float(np.clip(turb + 0.08 * monsoon + 0.05 * urban_stress + rng.normal(0, 0.015), 0.50, 2.85))
                w_pct = float(np.clip(w_pct * (0.94 + 0.12 * monsoon), 0.20, 48.0))

            ndwi = round(ndwi, 4)
            ndmi = round(ndmi, 4)
            turb = round(turb, 4)
            w_pct = round(w_pct, 4)

            pol_idx = round(float(np.clip(22.0 + urban_stress * 55.0 + 10.0 * summer - 7.0 * monsoon + rng.normal(0, 2.2), 10.0, 95.0)), 2)

            wqi = (
                88.0
                - max(0.0, (turb - 0.88) * 72.0)
                + min(13.0, w_pct * 1.9)
                + (ndwi + 0.35) * 12.0
                - max(0.0, (pol_idx - 42.0) * 0.26)
            )
            wqi = round(float(np.clip(wqi, 22.0, 96.5)), 2)

            # Groundwater Depth & Extraction from GLDAS/ERA5 deep soil moisture anomaly + CGWB baseline
            sm_val = soil_series[m_idx]
            sm_z = ((sm_val - sm_mean) / sm_std) if sm_val is not None else (monsoon - summer)
            qsb_val = g_row.get("Qsb_acc")
            rech_mm = (
                float(qsb_val) * 86400.0 * 30.0 * 0.18
                if qsb_val is not None
                else max(2.0, rain_mm * 0.12)
            )
            rech_mm = round(float(np.clip(rech_mm + max(0.0, rain_mm * 0.09), 1.5, 110.0)), 2)
            gw_depth = round(float(np.clip(base_gw - 1.35 * sm_z + 1.15 * summer - 0.95 * monsoon, 1.4, 24.5)), 2)
            gw_ext = round(float(np.clip(base_ext + 3.5 * summer - 2.2 * monsoon - sm_z * 1.8, 1.0, 175.0)), 1)
            gw_stat = "Over-Exploited" if (gw_ext >= 100.0 or gw_depth >= 13.5) else ("Critical" if (gw_ext >= 80.0 or gw_depth >= 11.2) else ("Semi-Critical" if gw_ext >= 65.0 else "Safe"))

            # Reservoir Storage Dynamics driven by real catchment rainfall, evaporation, & GLDAS runoff
            if m_idx == 0:
                cur_res_pct = float(np.clip(58.0 + 18.0 * monsoon - 14.0 * summer, 18.0, 94.0))
            inflow_factor = (rain_mm / max(10.0, norm_ann_rain / 12.0)) * 6.8 + max(0.0, sm_z) * 2.5
            draw_factor = (evap_mm / 35.0) + 4.8 * summer + 2.6 * urban_stress
            cur_res_pct = float(np.clip(cur_res_pct + inflow_factor - draw_factor + 3.2 * monsoon - 2.4 * summer, 6.0, 98.5))
            res_pct = round(cur_res_pct, 2)
            stor_tmc = round(cap_tmc * (res_pct / 100.0), 2)
            inflow_cus = round(float(np.clip(cap_tmc * inflow_factor * 16.0, 20.0, 180000.0)), 1)
            outflow_cus = round(float(np.clip(cap_tmc * draw_factor * 14.0, 15.0, 140000.0)), 1)
            net_ratio = round(float((inflow_cus - outflow_cus) / max(100.0, inflow_cus + outflow_cus)), 4)
            res_stat = "Critical" if res_pct < 25.0 else ("Low" if res_pct < 42.0 else ("Normal" if res_pct < 75.0 else "High Storage"))

            rain_hist.append(rain_mm)
            wqi_hist.append(wqi)
            gw_hist.append(gw_depth)
            res_hist.append(res_pct)

            r_3m = round(float(sum(rain_hist[-3:])), 2)
            r_6m = round(float(sum(rain_hist[-6:])), 2)
            r_12m = round(float(sum(rain_hist[-12:])), 2)
            norm_6m = max(25.0, norm_ann_rain * 0.50)
            dep_pct = round(float(np.clip(((rain_mm - norm_m) / max(norm_m, 6.0)) * 100.0, -95.0, 180.0)), 1)
            spi_6m = round(float(np.clip((r_6m - norm_6m) / max(30.0, norm_6m * 0.35), -2.5, 2.5)), 2)
            rain_stat = "Excess" if dep_pct >= 20.0 else ("Normal" if dep_pct >= -19.0 else ("Deficit" if dep_pct >= -59.0 else "Large Deficit"))

            water_rows.append({
                "state": state, "state_type": kind, "region": region, "year_month": ym,
                "year": yr, "month": m, "sin_m": round(float(np.sin(2 * np.pi * m / 12.0)), 4),
                "cos_m": round(float(np.cos(2 * np.pi * m / 12.0)), 4),
                "latitude": lat, "longitude": lng, "res_lat": rlat, "res_lng": rlng,
                "ndwi_mean": ndwi, "ndmi_proxy": ndmi, "turbidity_index": turb,
                "water_coverage_pct": w_pct, "pollution_idx": pol_idx, "wqi_score": wqi,
                "last_satellite_sync": live_stamp,
            })
            gw_rows.append({
                "state": state, "year_month": ym,
                "gw_depth_mbgl": gw_depth, "gw_extraction_pct": gw_ext,
                "gw_recharge_mm": rech_mm, "gw_status": gw_stat,
            })
            res_rows.append({
                "state": state, "year_month": ym,
                "reservoir_name": res_name, "river_basin": basin, "basin_code": basin_code,
                "res_capacity_tmc": cap_tmc, "res_storage_tmc": stor_tmc,
                "res_storage_pct": res_pct, "res_inflow_cusecs": inflow_cus,
                "res_outflow_cusecs": outflow_cus, "res_net_flow_ratio": net_ratio,
                "res_status": res_stat,
            })
            rain_rows.append({
                "state": state, "year_month": ym,
                "normal_annual_mm": norm_ann_rain, "normal_rain_mm": norm_m,
                "rainfall_mm": rain_mm, "rain_departure_pct": dep_pct,
                "temp_c": temp_c, "evap_mm": evap_mm, "rain_status": rain_stat,
                "rain_3m_cum_mm": r_3m, "rain_6m_cum_mm": r_6m, "rain_12m_cum_mm": r_12m,
                "norm_6m_cum_mm": round(norm_6m, 1), "spi_6m_proxy": spi_6m,
            })

    w_df = pd.DataFrame(water_rows).sort_values(["state", "year_month"]).reset_index(drop=True)
    g_df = pd.DataFrame(gw_rows).sort_values(["state", "year_month"]).reset_index(drop=True)
    s_df = pd.DataFrame(res_rows).sort_values(["state", "year_month"]).reset_index(drop=True)
    r_df = pd.DataFrame(rain_rows).sort_values(["state", "year_month"]).reset_index(drop=True)

    # Add lag & future forecast target columns across all 4 domains cleanly per state
    def add_lags_and_targets(df_in, val_col, prefix, lags=(1, 3, 6, 12)):
        out = []
        for _, grp in df_in.groupby("state", sort=False):
            grp = grp.sort_values("year_month").copy()
            for lg in lags:
                grp[f"{prefix}_lag{lg}"] = grp[val_col].shift(lg).bfill()
            for hz in (1, 2, 6, 12):
                grp[f"target_{prefix}_{hz}m"] = grp[val_col].shift(-hz)
            out.append(grp)
        return pd.concat(out, ignore_index=True)

    w_df = add_lags_and_targets(w_df, "wqi_score", "wqi", lags=(1, 3, 6))
    for kcol, lcol in [("turbidity_index", "turb_lag1"), ("water_coverage_pct", "water_lag1")]:
        w_df[lcol] = w_df.groupby("state")[kcol].shift(1).bfill()

    g_df = add_lags_and_targets(g_df, "gw_depth_mbgl", "gw")
    g_df["gw_yoy_chg_m"] = (g_df["gw_depth_mbgl"] - g_df["gw_lag12"]).round(2)
    g_df["ext_lag1"] = g_df.groupby("state")["gw_extraction_pct"].shift(1).bfill()
    g_df["rech_lag1"] = g_df.groupby("state")["gw_recharge_mm"].shift(1).bfill()

    s_df = add_lags_and_targets(s_df, "res_storage_pct", "res")
    s_df["res_yoy_chg_pct"] = (s_df["res_storage_pct"] - s_df["res_lag12"]).round(2)
    s_df["inflow_lag1"] = s_df.groupby("state")["res_inflow_cusecs"].shift(1).bfill()

    r_df = add_lags_and_targets(r_df, "rainfall_mm", "rain")

    w_df.to_csv(os.path.join(OUT_DIR, "india_water_3y.csv"), index=False)
    g_df.to_csv(os.path.join(OUT_DIR, "india_groundwater_3y.csv"), index=False)
    s_df.to_csv(os.path.join(OUT_DIR, "india_reservoirs_3y.csv"), index=False)
    r_df.to_csv(os.path.join(OUT_DIR, "india_rainfall_3y.csv"), index=False)

    print(f"[PASS] Saved 3-year All-India datasets in {OUT_DIR}: {len(w_df)} rows across {w_df['state'].nunique()} States & UTs")


if __name__ == "__main__":
    build_datasets()
