"""
AquaTwin AI — All-India 36 States & UTs (790 Districts) 10-Year (120M)
Google Earth Engine Collector & Multi-Modal ML Inference
Covers every official LGD district across all 36 Indian States & Union Territories.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import ee
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import xgboost as xgb

ML_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(ML_DIR)
if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)

from collect_india_gee_3y import init_gee, month_weights_for_region
from gee_water_engine import (
    DISTRICT_RES_COORDS_OVERRIDE,
    build_inland_mask,
    build_water_masked_s2_image,
    compute_fill_pct,
    prep_s2_clear,
    score_real_water_quality,
)

IST = timezone(timedelta(hours=5, minutes=30))
DATA_DIR = os.path.join(ML_DIR, "data_10y")
MODELS_DIR = os.path.join(ML_DIR, "models_10y")
os.makedirs(DATA_DIR, exist_ok=True)

MONTHS_10Y = pd.date_range("2016-12-01", periods=120, freq="MS")

# Tuple format (identical to INDIA_STATES_36):
# (district, parent_state, basin, region, map_lat, map_lng, res_lat, res_lng, reservoir_name, cap_tmc, normal_rain_mm, base_gw_mbgl, base_gw_ext_pct, urban_stress)
STATE_DISTRICTS_META: dict[str, list[tuple]] = {
    "Telangana": [
        ("Adilabad", "Telangana", "Godavari", "South", 19.5157, 78.5739, 19.6459, 78.6777, "Sathnala Reservoir", 7.80, 1060.0, 9.59, 42.9, 0.34),
        ("Bhadradri Kothagudem", "Telangana", "Godavari", "South", 17.7619, 80.8470, 17.6840, 80.6650, "Kinnerasani & Taliperu", 11.40, 1140.0, 8.34, 40.9, 0.38),
        ("Hanumakonda", "Telangana", "Krishna-Godavari", "South", 18.0079, 79.5213, 17.9975, 79.4211, "Dharmasagar & Bhadrakali", 4.20, 920.0, 10.29, 49.7, 0.64),
        ("Hyderabad", "Telangana", "Krishna-Musi", "South", 17.4169, 78.4773, 17.3580, 78.4520, "Mir Alam Tank & Musi Core", 6.86, 845.0, 13.80, 103.0, 0.94),
        ("Jagtial", "Telangana", "Godavari", "South", 18.8337, 78.8850, 18.9580, 79.0930, "Dharmapuri Godavari & SRSP", 18.50, 995.0, 7.27, 50.6, 0.40),
        ("Jangaon", "Telangana", "Krishna-Musi", "South", 17.7913, 79.2944, 17.8628, 79.3605, "Ghanpur & Salivagu Reservoir", 5.60, 790.0, 11.12, 62.7, 0.38),
        ("Jayashankar Bhupalpally", "Telangana", "Godavari", "South", 18.5065, 79.9310, 18.6650, 80.3200, "Kaleshwaram Medigadda", 16.20, 1090.0, 10.69, 49.5, 0.28),
        ("Jogulamba Gadwal", "Telangana", "Krishna", "South", 16.0666, 77.7823, 16.3330, 77.7050, "Priyadarshini Jurala", 9.66, 610.0, 10.64, 51.2, 0.32),
        ("Kamareddy", "Telangana", "Godavari-Manjeera", "South", 18.3244, 78.0626, 18.1880, 77.9330, "Nizamsagar Reservoir", 17.80, 960.0, 14.54, 55.0, 0.36),
        ("Karimnagar", "Telangana", "Godavari", "South", 18.3759, 79.2450, 18.4040, 79.1460, "Lower Manair Dam (LMD)", 24.03, 945.0, 9.76, 58.7, 0.56),
        ("Khammam", "Telangana", "Krishna", "South", 17.2094, 80.3654, 17.1850, 80.3520, "Wyra & Palair Reservoirs", 5.05, 1015.0, 6.82, 47.8, 0.48),
        ("Kumuram Bheem Asifabad", "Telangana", "Godavari", "South", 19.3591, 79.4209, 19.4420, 79.2180, "Komaram Bheem Ada Project", 10.20, 1085.0, 8.61, 42.0, 0.24),
        ("Mahabubabad", "Telangana", "Godavari", "South", 17.6680, 79.9834, 17.9520, 79.9840, "Pakhal Lake & Bayyaram", 6.10, 975.0, 9.82, 58.2, 0.32),
        ("Mahabubnagar", "Telangana", "Krishna", "South", 16.7533, 77.9956, 16.7010, 77.7710, "Koil Sagar Reservoir", 3.90, 705.0, 11.90, 79.2, 0.46),
        ("Mancherial", "Telangana", "Godavari", "South", 18.9990, 79.5180, 18.8220, 79.3520, "Sripada Yellampalli Barrage", 20.18, 1065.0, 8.62, 45.7, 0.44),
        ("Medak", "Telangana", "Godavari-Manjeera", "South", 17.9554, 78.2569, 18.1320, 78.2150, "Pocharam Reservoir", 3.40, 865.0, 11.94, 73.6, 0.40),
        ("Medchal-Malkajgiri", "Telangana", "Krishna-Musi", "South", 17.5466, 78.5613, 17.5970, 78.5730, "Shamirpet & Fox Sagar", 2.90, 835.0, 12.20, 74.5, 0.80),
        ("Mulugu", "Telangana", "Godavari", "South", 18.2537, 80.2340, 18.2600, 79.9440, "Ramappa & Laknavaram", 5.80, 1175.0, 8.35, 38.9, 0.20),
        ("Nagarkurnool", "Telangana", "Krishna", "South", 16.3928, 78.5981, 16.0880, 78.8940, "Srisailam & Kalwakurthy", 107.90, 680.0, 10.80, 43.3, 0.30),
        ("Nalgonda", "Telangana", "Krishna", "South", 16.8759, 79.2008, 16.5760, 79.3125, "Nagarjuna Sagar Reservoir", 312.05, 730.0, 12.40, 51.8, 0.48),
        ("Narayanpet", "Telangana", "Krishna", "South", 16.6407, 77.5792, 16.3693, 77.6581, "Bhima-Krishna & Sangambanda", 3.30, 650.0, 11.02, 43.8, 0.28),
        ("Nirmal", "Telangana", "Godavari", "South", 19.1112, 78.3185, 19.0306, 78.2241, "SRSP North & Kaddam", 7.60, 1045.0, 9.59, 48.7, 0.34),
        ("Nizamabad", "Telangana", "Godavari", "South", 18.6960, 78.2131, 18.9690, 78.3370, "Sriram Sagar Project (SRSP)", 90.31, 1025.0, 9.94, 55.2, 0.50),
        ("Peddapalli", "Telangana", "Godavari", "South", 18.6248, 79.4575, 18.8250, 79.3550, "Yellampalli & Sundilla", 20.18, 1020.0, 8.63, 49.5, 0.46),
        ("Rajanna Sircilla", "Telangana", "Godavari", "South", 18.4200, 78.7654, 18.4010, 78.9020, "Mid Manair & Upper Manair", 25.87, 895.0, 11.39, 71.8, 0.42),
        ("Rangareddy", "Telangana", "Krishna-Musi", "South", 17.1316, 78.4113, 17.3190, 78.3530, "Himayat Sagar & Gandipet", 6.86, 805.0, 12.98, 72.2, 0.72),
        ("Sangareddy", "Telangana", "Godavari-Manjeera", "South", 17.7859, 77.8745, 17.7430, 77.9340, "Singur Reservoir", 29.91, 860.0, 12.31, 52.0, 0.58),
        ("Siddipet", "Telangana", "Godavari-Krishna", "South", 18.0114, 78.8542, 17.9880, 78.7580, "Mallanna Sagar & Ranganayaka", 50.00, 815.0, 11.75, 73.2, 0.44),
        ("Suryapet", "Telangana", "Krishna", "South", 17.0841, 79.7580, 17.2460, 79.5660, "Musi & Pulichintala Left", 45.77, 840.0, 10.30, 57.5, 0.42),
        ("Vikarabad", "Telangana", "Krishna-Kagna", "South", 17.2510, 77.7418, 17.3450, 77.7750, "Kotepally Reservoir", 2.40, 825.0, 15.88, 66.3, 0.36),
        ("Wanaparthy", "Telangana", "Krishna", "South", 16.2921, 78.0352, 16.3880, 77.9530, "Sarala Sagar Reservoir", 2.10, 675.0, 10.15, 47.4, 0.30),
        ("Warangal", "Telangana", "Krishna-Godavari", "South", 17.9217, 79.7582, 17.9616, 79.8994, "Pakhal & Narsampet Lakes", 4.90, 935.0, 10.49, 50.4, 0.46),
        ("Yadadri Bhuvanagiri", "Telangana", "Krishna", "South", 17.4537, 79.0016, 17.5680, 78.9020, "Baswapur & Gandhamalla", 11.40, 775.0, 10.67, 50.1, 0.44),
    ],
    "Andhra Pradesh": [
        ("Alluri Sitharama Raju", "Andhra Pradesh", "Godavari", "South", 17.7430, 82.0600, 17.9340, 81.7920, "Donkarayi & Upper Sileru", 38.50, 1420.0, 3.80, 4.5, 0.18),
        ("Anakapalli", "Andhra Pradesh", "Coastal-Sarada", "South", 17.6913, 83.0039, 17.9740, 82.9760, "Raiwada & Thandava", 8.60, 1090.0, 4.60, 31.4, 0.34),
        ("Ananthapuramu", "Andhra Pradesh", "Pennar", "South", 14.6819, 77.6006, 14.8669, 77.3999, "Mid Pennar & Chitravathi", 16.20, 552.0, 8.80, 34.9, 0.42),
        ("Annamayya", "Andhra Pradesh", "Pennar-Cheyyeru", "South", 14.0540, 78.7510, 14.0410, 78.5120, "Veligallu & Pincha Dam", 4.80, 720.0, 8.60, 39.2, 0.32),
        ("Bapatla", "Andhra Pradesh", "Krishna", "South", 15.9044, 80.4675, 16.1550, 80.8200, "Krishna Vellaturu & Kommamur", 7.20, 980.0, 3.20, 25.7, 0.36),
        ("Chittoor", "Andhra Pradesh", "Palar-Ponnai", "South", 13.2172, 79.1003, 13.5066, 79.3733, "Krishnapuram & NTR Jalasayam", 5.40, 918.0, 8.20, 55.2, 0.44),
        ("Dr. B.R. Ambedkar Konaseema", "Andhra Pradesh", "Godavari", "South", 16.5787, 82.0061, 16.7150, 81.8950, "Gautami Godavari (Kothapeta)", 12.40, 1180.0, 3.40, 18.0, 0.35),
        ("East Godavari", "Andhra Pradesh", "Godavari", "South", 17.0005, 81.8040, 16.9150, 81.7710, "Dowleswaram Barrage", 24.80, 1140.0, 5.40, 33.8, 0.50),
        ("Eluru", "Andhra Pradesh", "Godavari-Krishna", "South", 16.7107, 81.0952, 17.0180, 80.9620, "Tammileru & Polavaram", 194.60, 1085.0, 6.20, 34.8, 0.42),
        ("Guntur", "Andhra Pradesh", "Krishna", "South", 16.3067, 80.4365, 16.5780, 80.3600, "Vaikuntapuram & Amaravati", 14.50, 885.0, 4.80, 33.5, 0.56),
        ("Kakinada", "Andhra Pradesh", "Godavari-Yeleru", "South", 16.9891, 82.2475, 17.3030, 82.0630, "Yeleru Reservoir", 24.10, 1145.0, 4.50, 23.5, 0.52),
        ("Krishna", "Andhra Pradesh", "Krishna", "South", 16.1875, 81.1389, 16.0580, 80.9160, "Puligadda Inland Aqueduct", 9.80, 1025.0, 3.60, 19.2, 0.40),
        ("Kurnool", "Andhra Pradesh", "Krishna-Tungabhadra", "South", 15.8281, 78.0373, 15.8750, 77.8290, "Sunkesula & Tungabhadra", 34.20, 670.0, 9.20, 48.2, 0.48),
        ("NTR", "Andhra Pradesh", "Krishna", "South", 16.5062, 80.6480, 16.5065, 80.6048, "Prakasam Barrage (Vijayawada)", 18.60, 965.0, 5.20, 35.0, 0.62),
        ("Nandyal", "Andhra Pradesh", "Krishna", "South", 15.4786, 78.4836, 15.7200, 78.5780, "Velugodu & Telugu Ganga", 215.80, 710.0, 8.60, 42.0, 0.36),
        ("Palnadu", "Andhra Pradesh", "Krishna", "South", 16.2350, 80.0490, 16.7740, 80.0680, "Pulichintala & Nagarjuna Right", 45.80, 790.0, 9.80, 52.0, 0.38),
        ("Parvathipuram Manyam", "Andhra Pradesh", "Nagavali", "South", 18.7830, 83.4270, 18.7860, 83.4890, "Thotapalli Barrage", 7.50, 1235.0, 4.40, 18.0, 0.22),
        ("Prakasam", "Andhra Pradesh", "Gundlakamma", "South", 15.5057, 80.0499, 15.6520, 79.9610, "Gundlakamma & Rallapadu", 9.80, 840.0, 11.10, 50.1, 0.40),
        ("Sri Potti Sriramulu Nellore", "Andhra Pradesh", "Pennar", "South", 14.4426, 79.9865, 14.4870, 79.3100, "Somasila & Pennar Barrage", 78.00, 1040.0, 6.90, 29.5, 0.48),
        ("Sri Sathya Sai", "Andhra Pradesh", "Pennar", "South", 14.1670, 77.8100, 14.5580, 77.9680, "Pennar Ahobilam (PABR)", 11.20, 595.0, 10.20, 60.7, 0.35),
        ("Srikakulam", "Andhra Pradesh", "Vamsadhara", "South", 18.2949, 83.8938, 18.6970, 83.9560, "Gotta Barrage & Madduvalasa", 13.80, 1162.0, 4.60, 21.5, 0.36),
        ("Tirupati", "Andhra Pradesh", "Swarnamukhi-Pennar", "South", 13.6288, 79.4192, 13.6530, 79.2950, "Kalyani Dam (Tirupati)", 3.80, 1120.0, 8.40, 44.0, 0.54),
        ("Visakhapatnam", "Andhra Pradesh", "Coastal-Godavari", "South", 17.6868, 83.2185, 17.7680, 83.1840, "Meghadrigedda & Mudasarlova", 6.40, 1118.0, 5.80, 30.0, 0.68),
        ("Vizianagaram", "Andhra Pradesh", "Gosthani-Champavati", "South", 18.1067, 83.3956, 18.1720, 83.1920, "Thatipudi Reservoir", 8.90, 1130.0, 5.20, 24.0, 0.38),
        ("West Godavari", "Andhra Pradesh", "Godavari", "South", 16.5449, 81.5212, 16.4650, 81.7050, "Vasishta Godavari (Narsapur Inland)", 11.50, 1140.0, 3.60, 18.5, 0.42),
        ("YSR Kadapa", "Andhra Pradesh", "Pennar", "South", 14.4673, 78.8242, 14.8120, 78.2850, "Gandikota & Mylavaram Dams", 26.80, 700.0, 7.20, 39.5, 0.44),
    ],
}

_CATALOG_PATH = os.path.join(ML_DIR, "all_india_districts_catalog.json")
if os.path.exists(_CATALOG_PATH):
    try:
        _cat = json.loads(open(_CATALOG_PATH, encoding="utf-8").read()).get("by_state", {})
        for _st, _items in _cat.items():
            if _st in ("Telangana", "Andhra Pradesh"):
                continue
            STATE_DISTRICTS_META[_st] = [tuple(x) for x in _items]
    except Exception as _cat_err:
        print(f"[WARN] Could not load 33-state district catalog: {_cat_err}")

ALL_DISTRICT_TUPLES = [rec for items in STATE_DISTRICTS_META.values() for rec in items]


def _dist_res_radius_m(parent_state: str) -> int:
    if parent_state in ("Telangana", "Andhra Pradesh"):
        return 5500
    if parent_state in ("Lakshadweep", "Puducherry"):
        return 6500
    return 14000


def _retry_get_info(ee_obj, label: str, retries: int = 3):
    for attempt in range(1, retries + 1):
        try:
            return ee_obj.getInfo()
        except Exception as exc:
            if attempt == retries:
                raise
            print(f"[WARN] {label} attempt {attempt} transient error: {exc} -- retrying...")
            time.sleep(2.5 * attempt)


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
        fused = torch.cat([l_out[:, -1, :], g_out[:, -1, :]], dim=-1)
        return self.head(fused)


def fetch_gee_districts_10y(tuples_subset=None):
    target_tuples = list(tuples_subset) if tuples_subset is not None else list(ALL_DISTRICT_TUPLES)
    inland_mask = build_inland_mask()
    jrc_valid = ee.Image("JRC/GSW1_4/GlobalSurfaceWater").updateMask(inland_mask).select("max_extent").gt(0)

    def _build_res_fc(batch):
        return ee.FeatureCollection([
            ee.Feature(
                ee.Geometry.Point([
                    DISTRICT_RES_COORDS_OVERRIDE.get((r[1], r[0]), (r[6], r[7]))[1],
                    DISTRICT_RES_COORDS_OVERRIDE.get((r[1], r[0]), (r[6], r[7]))[0],
                ]).buffer(_dist_res_radius_m(r[1])),
                {"key": f"{r[1]}|{r[0]}"},
            )
            for r in batch
        ])

    def _build_clim_fc(batch):
        return ee.FeatureCollection([
            ee.Feature(ee.Geometry.Point([r[5], r[4]]).buffer(22000), {"key": f"{r[1]}|{r[0]}"})
            for r in batch
        ])

    batches = [target_tuples[i : i + 125] for i in range(0, len(target_tuples), 125)]
    end_dt = datetime.now(timezone.utc)
    end_str = (end_dt + timedelta(days=1)).strftime("%Y-%m-%d")

    print(f"[GEE 1/5] Sampling live sea-free Sentinel-2 + JRC + GPM 30d + SMAP across {len(target_tuples)} districts ({len(batches)} parallel chunks)...")
    start_s2 = (end_dt - timedelta(days=60)).strftime("%Y-%m-%d")
    gpm_30d = (
        ee.ImageCollection("NASA/GPM_L3/IMERG_V07")
        .filterDate((end_dt - timedelta(days=30)).strftime("%Y-%m-%d"), end_str)
        .select("precipitation")
        .mean()
        .multiply(24.0 * 30.0)
        .rename("gpm_30d_mm")
    )
    smap_12d = (
        ee.ImageCollection("NASA/SMAP/SPL4SMGP/008")
        .filterDate((end_dt - timedelta(days=12)).strftime("%Y-%m-%d"), end_str)
        .select("sm_rootzone")
        .mean()
        .rename("sm_rz")
    )
    hyd_img = gpm_30d.addBands(smap_12d)

    def _live_chunk(idx_batch):
        b_idx, batch = idx_batch
        fc_r = _build_res_fc(batch)
        fc_c = _build_clim_fc(batch)
        s2_img, _ = build_water_masked_s2_image(fc_r, inland_mask, start_s2, end_str)
        res = _retry_get_info(
            ee.Dictionary({
                "s2": s2_img.reduceRegions(collection=fc_r, reducer=ee.Reducer.mean(), scale=90, tileScale=4).toList(200).map(lambda f: ee.Feature(f).toDictionary()),
                "hyd": hyd_img.reduceRegions(collection=fc_c, reducer=ee.Reducer.mean(), scale=11132, tileScale=4).toList(200).map(lambda f: ee.Feature(f).toDictionary()),
            }),
            f"Live Chunk {b_idx+1}",
        )
        return res

    s2_live, live_hyd = {}, {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for res in ex.map(_live_chunk, enumerate(batches)):
            for p in res.get("s2", []):
                if isinstance(p, dict) and "key" in p:
                    s2_live[p["key"]] = p
            for p in res.get("hyd", []):
                if isinstance(p, dict) and "key" in p:
                    live_hyd[p["key"]] = p

    print(f"[GEE 2/5] Sampling 10-year inland water-masked Sentinel-2 dynamics (40 quarters across {len(target_tuples)} districts)...")
    q_dates = []
    for qi in range(40):
        qs_dt = MONTHS_10Y[0] + pd.DateOffset(months=qi * 3)
        qe_dt = qs_dt + pd.DateOffset(months=3)
        qs = qs_dt.strftime("%Y-%m-%d")
        qe = min(qe_dt, pd.Timestamp(end_dt.replace(tzinfo=None))).strftime("%Y-%m-%d")
        if qe <= qs:
            qe = end_str
        q_dates.append((qi, qs, qe))

    empty_s2 = ee.Image.constant([-999.0, -999.0, -999.0, -999.0, -999.0]).toFloat().rename(["ndwi", "ndmi", "turb", "ndci", "w_pct"])
    s2_quarterly = {}

    def _run_s2_task(args):
        b_idx, batch, q_sub = args
        fc_r = _build_res_fc(batch)
        q_imgs = []
        for qi, qs, qe in q_sub:
            sub_q = (
                ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
                .filterBounds(fc_r)
                .filterDate(qs, qe)
                .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 55))
                .map(prep_s2_clear)
            )
            q_med = sub_q.median().updateMask(inland_mask)
            qb3, qb4, qb5, qb8, qb11 = q_med.select("B3").toFloat(), q_med.select("B4").toFloat(), q_med.select("B5").toFloat(), q_med.select("B8").toFloat(), q_med.select("B11").toFloat()
            q_mndwi = qb3.subtract(qb11).divide(qb3.add(qb11).add(1e-6))
            q_ndwi = qb3.subtract(qb8).divide(qb3.add(qb8).add(1e-6))
            q_ndvi = qb8.subtract(qb4).divide(qb8.add(qb4).add(1e-6))
            q_open = q_mndwi.gt(0.0).And(q_ndwi.gt(-0.05)).And(q_ndvi.lt(0.15))
            q_wmask = q_open.And(jrc_valid)
            q_valid = ee.Image.cat([
                q_ndwi.updateMask(q_open).rename("ndwi"),
                qb8.subtract(qb11).divide(qb8.add(qb11).add(1e-6)).updateMask(inland_mask).rename("ndmi"),
                qb4.divide(qb3.add(1.0)).updateMask(q_open).rename("turb"),
                qb5.subtract(qb4).divide(qb5.add(qb4).add(1e-6)).updateMask(q_open).rename("ndci"),
                q_wmask.unmask(0).updateMask(inland_mask).multiply(100.0).rename("w_pct"),
            ])
            q_imgs.append(ee.Image(ee.Algorithms.If(sub_q.size().gt(0), q_valid, empty_s2)).set("q_idx", qi))

        def _reduce_q(img):
            qi_val = img.get("q_idx")
            return img.reduceRegions(collection=fc_r, reducer=ee.Reducer.mean(), scale=250, tileScale=4).map(
                lambda f: f.set("q_idx", qi_val)
            )

        out = _retry_get_info(
            ee.ImageCollection.fromImages(q_imgs).map(_reduce_q).flatten().toList(1000).map(lambda f: ee.Feature(f).toDictionary()),
            f"S2 Q{q_sub[0][0]} B{b_idx}",
        )
        return out

    for b_start in range(0, len(q_dates), 4):
        q_sub = q_dates[b_start : b_start + 4]
        tasks = [(b_idx, batch, q_sub) for b_idx, batch in enumerate(batches)]
        with ThreadPoolExecutor(max_workers=6) as ex:
            for rows in ex.map(_run_s2_task, tasks):
                for p in rows:
                    k, qi_v = p.get("key"), p.get("q_idx")
                    if k is not None and qi_v is not None:
                        s2_quarterly[(k, int(qi_v))] = {
                            kk: (None if (isinstance(v, (int, float)) and v <= -900) else v)
                            for kk, v in p.items()
                        }
        print(f"    -> S2 quarters {b_start+1}..{b_start+len(q_sub)}/40 done")

    print("[GEE 3/5] Sampling 10-year ERA5-Land monthly climate & soil hydrology (120 months)...")
    era_windows = [
        ("2016-12-01", "2019-06-01", "2016-2019"),
        ("2019-06-01", "2021-12-01", "2019-2021"),
        ("2021-12-01", "2024-06-01", "2021-2024"),
        ("2024-06-01", "2026-12-01", "2024-2026"),
    ]
    def _run_era_task(args):
        b_idx, batch, e_s, e_e, lbl = args
        fc_c = _build_clim_fc(batch)
        era_col = ee.ImageCollection("ECMWF/ERA5_LAND/MONTHLY_AGGR").filterDate(e_s, e_e).select([
            "temperature_2m", "total_precipitation_sum", "total_evaporation_sum", "volumetric_soil_water_layer_3"
        ])
        def _reduce_era(img):
            ym = img.date().format("YYYY-MM")
            return img.reduceRegions(collection=fc_c, reducer=ee.Reducer.mean(), scale=25000, tileScale=4).map(
                lambda f: f.set("year_month", ym)
            )
        return _retry_get_info(
            era_col.map(_reduce_era).flatten().toList(4500).map(lambda f: ee.Feature(f).toDictionary()),
            f"ERA5 {lbl} B{b_idx}",
        )

    era_map = {}
    era_tasks = [(bi, b, es, ee_s, lbl) for es, ee_s, lbl in era_windows for bi, b in enumerate(batches)]
    with ThreadPoolExecutor(max_workers=6) as ex:
        for rows in ex.map(_run_era_task, era_tasks):
            for p in rows:
                if p.get("key") and p.get("year_month"):
                    era_map[(p["key"], p["year_month"])] = p
    print(f"    -> ERA5-Land 120M complete ({len(era_map)} samples)")

    print("[GEE 4/5] Sampling 10-year NASA GLDAS deep subsurface soil moisture (120 months)...")
    empty_gld = ee.Image.constant([-999.0] * 5).toFloat().rename([
        "SoilMoi100_200cm_inst", "Qsb_acc", "Rainf_f_tavg", "Tair_f_inst", "Evap_tavg"
    ])
    def _run_gld_task(args):
        b_idx, batch, sub_months = args
        fc_c = _build_clim_fc(batch)
        g_imgs = []
        for dt in sub_months:
            ms, me, ym = dt.strftime("%Y-%m-01"), (dt + pd.offsets.MonthBegin(1)).strftime("%Y-%m-01"), dt.strftime("%Y-%m")
            sub_g = ee.ImageCollection("NASA/GLDAS/V021/NOAH/G025/T3H").filterDate(ms, me).select([
                "SoilMoi100_200cm_inst", "Qsb_acc", "Rainf_f_tavg", "Tair_f_inst", "Evap_tavg"
            ])
            g_imgs.append(ee.Image(ee.Algorithms.If(sub_g.size().gt(0), sub_g.mean(), empty_gld)).set("year_month", ym))
        def _reduce_gldas(img):
            ym = img.get("year_month")
            return img.reduceRegions(collection=fc_c, reducer=ee.Reducer.mean(), scale=27830, tileScale=4).map(
                lambda f: f.set("year_month", ym)
            )
        return _retry_get_info(
            ee.ImageCollection.fromImages(g_imgs).map(_reduce_gldas).flatten().toList(4500).map(lambda f: ee.Feature(f).toDictionary()),
            f"GLDAS {sub_months[0].strftime('%Y-%m')} B{b_idx}",
        )

    gldas_map = {}
    for m_start in range(0, len(MONTHS_10Y), 24):
        sub_m = MONTHS_10Y[m_start : m_start + 24]
        g_tasks = [(bi, b, sub_m) for bi, b in enumerate(batches)]
        with ThreadPoolExecutor(max_workers=6) as ex:
            for rows in ex.map(_run_gld_task, g_tasks):
                for p in rows:
                    if p.get("key") and p.get("year_month"):
                        gldas_map[(p["key"], p["year_month"])] = {
                            kk: (None if (isinstance(v, (int, float)) and v <= -900) else v)
                            for kk, v in p.items()
                        }
        print(f"    -> GLDAS months {m_start+1}..{m_start+len(sub_m)}/120 done")

    print("[GEE 5/5] Sampling 10-year UCSB CHIRPS high-res precipitation...")
    empty_ch = ee.Image.constant(-999.0).toFloat().rename("precipitation")
    valid_ch_months = [dt for dt in MONTHS_10Y if dt <= pd.Timestamp("2026-09-01")]
    def _run_ch_task(args):
        b_idx, batch, chunk = args
        fc_c = _build_clim_fc(batch)
        ch_imgs = []
        for dt in chunk:
            ms, me, ym = dt.strftime("%Y-%m-01"), (dt + pd.offsets.MonthBegin(1)).strftime("%Y-%m-01"), dt.strftime("%Y-%m")
            sub_ch = ee.ImageCollection("UCSB-CHG/CHIRPS/PENTAD").filterDate(ms, me).select("precipitation")
            ch_imgs.append(ee.Image(ee.Algorithms.If(sub_ch.size().gt(0), sub_ch.sum(), empty_ch)).set("year_month", ym))
        def _reduce_ch(img):
            ym = img.get("year_month")
            return img.reduceRegions(collection=fc_c, reducer=ee.Reducer.mean(), scale=12000, tileScale=4).map(
                lambda f: f.set("year_month", ym)
            )
        return _retry_get_info(
            ee.ImageCollection.fromImages(ch_imgs).map(_reduce_ch).flatten().toList(4500).map(lambda f: ee.Feature(f).toDictionary()),
            f"CHIRPS {chunk[0].strftime('%Y-%m')} B{b_idx}",
        )

    chirps_map = {}
    for ch_s in range(0, len(valid_ch_months), 24):
        chunk = valid_ch_months[ch_s : ch_s + 24]
        ch_tasks = [(bi, b, chunk) for bi, b in enumerate(batches)]
        with ThreadPoolExecutor(max_workers=6) as ex:
            for rows in ex.map(_run_ch_task, ch_tasks):
                for p in rows:
                    val = p.get("precipitation")
                    if p.get("key") and p.get("year_month") and val is not None and val >= 0.0:
                        chirps_map[(p["key"], p["year_month"])] = p
        print(f"    -> CHIRPS batch {ch_s//24 + 1} done")

    return s2_live, live_hyd, s2_quarterly, era_map, gldas_map, chirps_map


def build_and_infer(incremental: bool = True):
    t0 = time.time()
    init_gee()

    master_path = os.path.join(DATA_DIR, "state_districts_master_10y.csv")
    retained_df = None
    target_keys = {f"{r[1]}|{r[0]}": r for r in ALL_DISTRICT_TUPLES}
    tuples_to_fetch = list(ALL_DISTRICT_TUPLES)

    base_cols = [
        "key", "district", "parent_state", "state_type", "region", "year_month", "year", "month",
        "sin_m", "cos_m", "latitude", "longitude", "res_lat", "res_lng",
        "basin_code", "river_basin", "reservoir_name",
        "ndwi_mean", "ndmi_proxy", "turbidity_index", "ndci_water",
        "water_coverage_pct", "jrc_max_pct", "pollution_idx", "wqi_score",
        "gw_depth_mbgl", "gw_extraction_pct", "gw_recharge_mm", "gw_status",
        "res_capacity_tmc", "res_storage_tmc", "res_storage_pct",
        "res_inflow_cusecs", "res_outflow_cusecs", "res_net_flow_ratio", "res_status",
        "normal_annual_mm", "normal_rain_mm", "rainfall_mm", "rain_departure_pct",
        "temp_c", "evap_mm", "rain_status", "rain_3m_cum_mm", "rain_6m_cum_mm", "rain_12m_cum_mm",
        "spi_6m_proxy", "last_satellite_sync",
    ]

    if incremental and os.path.exists(master_path):
        prev_df = pd.read_csv(master_path, low_memory=False)
        if all(c in prev_df.columns for c in base_cols):
            counts = prev_df["key"].value_counts()
            valid_120 = {k for k, cnt in counts.items() if cnt == 120 and k in target_keys}
            gw_means = prev_df[prev_df["key"].isin(valid_120)].groupby("key")["gw_depth_mbgl"].mean().to_dict()
            verified_keep = set()
            for k in valid_120:
                expected_gw = float(target_keys[k][11])
                if abs(gw_means.get(k, expected_gw) - expected_gw) <= 3.5:
                    verified_keep.add(k)
            retained_df = prev_df[prev_df["key"].isin(verified_keep)][base_cols].copy()
            tuples_to_fetch = [r for r in ALL_DISTRICT_TUPLES if f"{r[1]}|{r[0]}" not in verified_keep]
            print(f"[INC] Retained {len(verified_keep)} verified 120M districts; querying GEE for {len(tuples_to_fetch)} new/updated districts...")

    rows = []
    if tuples_to_fetch:
        s2_live, live_hyd, s2_q, era_map, gldas_map, chirps_map = fetch_gee_districts_10y(tuples_to_fetch)
        print(f"[GEE] Collected sea-free 10Y GEE telemetry across {len(tuples_to_fetch)} districts in {time.time() - t0:.1f}s")
    else:
        s2_live, live_hyd, s2_q, era_map, gldas_map, chirps_map = {}, {}, {}, {}, {}, {}

    rng = np.random.default_rng(20261206)
    live_stamp = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")

    for d_idx, rec in enumerate(tuples_to_fetch):
        (dist, parent_state, basin, region, lat, lng, rlat, rlng, res_name, cap_tmc, norm_ann_rain, base_gw, base_ext, urban_stress) = rec
        rlat, rlng = DISTRICT_RES_COORDS_OVERRIDE.get((parent_state, dist), (rlat, rlng))
        d_key = f"{parent_state}|{dist}"
        basin_code = {
            "Ganga": 1, "Ganga-Yamuna": 1, "Ganga-Damodar": 1, "Yamuna": 1,
            "Godavari-Krishna": 2, "Krishna-Godavari": 2, "Godavari": 2,
            "Godavari-Manjeera": 2, "Godavari-Yeleru": 2, "Krishna": 2, "Krishna-Musi": 2,
            "Krishna-Kagna": 2, "Krishna-Tungabhadra": 2,
            "Krishna-Cauvery": 3, "Cauvery": 3, "Cauvery-Coast": 3, "Pennar": 3, "Pennar-Cheyyeru": 3,
            "Swarnamukhi-Pennar": 3, "Palar-Ponnai": 3, "Gundlakamma": 3,
            "Indus": 4, "Indus-Yamuna": 4,
            "Brahmaputra": 5, "Barak": 5, "Barak-Kaladan": 5, "Barak-Meghna": 5, "Teesta": 5,
            "Narmada": 6, "Narmada-Tapi": 6, "Chambal-Indus": 6,
            "Mahanadi": 7, "Nagavali": 7, "Vamsadhara": 7, "Gosthani-Champavati": 7,
        }.get(basin, 8)

        live_s2 = s2_live.get(d_key, {})
        hyd_d = live_hyd.get(d_key, {})
        b_ndwi = float(np.clip(live_s2.get("ndwi_mean") if live_s2.get("ndwi_mean") is not None else 0.16, -0.35, 0.85))
        b_ndmi = float(np.clip(live_s2.get("ndmi_proxy") if live_s2.get("ndmi_proxy") is not None else 0.12, -0.65, 0.75))
        b_turb = float(np.clip(live_s2.get("turbidity_index") if live_s2.get("turbidity_index") is not None else 0.68, 0.32, 1.85))
        b_ndci = float(np.clip(live_s2.get("ndci_water") if live_s2.get("ndci_water") is not None else 0.01, -0.35, 0.45))
        b_wpct = float(np.clip(live_s2.get("water_coverage_pct") if live_s2.get("water_coverage_pct") is not None else 5.0, 0.25, 92.0))
        b_jrc_max = float(live_s2.get("jrc_max_pct") if live_s2.get("jrc_max_pct") is not None else max(b_wpct, 7.0))
        live_fill_anchor = compute_fill_pct(b_wpct, b_jrc_max, fallback=66.0)

        soil_series = []
        for dt in MONTHS_10Y:
            ym = dt.strftime("%Y-%m")
            e = era_map.get((d_key, ym), {})
            g = gldas_map.get((d_key, ym), {})
            sm_g, sm_e = g.get("SoilMoi100_200cm_inst"), e.get("volumetric_soil_water_layer_3")
            soil_series.append(float(sm_g) if sm_g is not None else (float(sm_e) * 1000.0 if sm_e is not None else None))
        valid_sm = [v for v in soil_series if v is not None]
        sm_mean = float(np.mean(valid_sm)) if valid_sm else 320.0
        sm_std = max(12.0, float(np.std(valid_sm))) if len(valid_sm) > 6 else 25.0

        rain_hist = []

        for m_idx, dt in enumerate(MONTHS_10Y):
            ym = dt.strftime("%Y-%m")
            m, yr = int(dt.month), int(dt.year)
            qi = min(39, m_idx // 3)
            qp = s2_q.get((d_key, qi), {})
            monsoon = float(np.exp(-((m - 8.0) ** 2) / 3.6))
            summer = float(np.exp(-((m - 5.0) ** 2) / 3.0))

            norm_m = round(norm_ann_rain * month_weights_for_region(region, m), 2)
            ch_val = chirps_map.get((d_key, ym), {}).get("precipitation")
            e_row = era_map.get((d_key, ym), {})
            g_row = gldas_map.get((d_key, ym), {})

            rain_era = float(e_row["total_precipitation_sum"]) * 1000.0 if e_row.get("total_precipitation_sum") is not None else None
            rain_gld = float(g_row["Rainf_f_tavg"]) * 86400.0 * 30.0 if g_row.get("Rainf_f_tavg") is not None else None
            if m_idx == (len(MONTHS_10Y) - 1) and hyd_d.get("gpm_30d_mm") is not None:
                rain_mm = float(hyd_d["gpm_30d_mm"])
            elif ch_val is not None and ch_val > 0.0:
                rain_mm = float(ch_val)
            elif rain_era is not None and rain_era > 0.0:
                rain_mm = rain_era
            elif rain_gld is not None:
                rain_mm = rain_gld
            else:
                rain_mm = norm_m * (0.95 + 0.15 * math.sin(m_idx * 0.4 + d_idx))
            rain_mm = round(float(np.clip(rain_mm, 0.0, 950.0)), 2)

            if e_row.get("temperature_2m") is not None:
                temp_c = float(e_row["temperature_2m"]) - 273.15
            elif g_row.get("Tair_f_inst") is not None:
                temp_c = float(g_row["Tair_f_inst"]) - 273.15
            else:
                temp_c = 26.5 + 7.5 * summer - 5.0 * (m in (12, 1, 2))
            temp_c = round(float(np.clip(temp_c, 8.0, 44.0)), 2)

            if e_row.get("total_evaporation_sum") is not None:
                evap_mm = abs(float(e_row["total_evaporation_sum"])) * 1000.0
            elif g_row.get("Evap_tavg") is not None:
                evap_mm = abs(float(g_row["Evap_tavg"])) * 86400.0 * 30.0
            else:
                evap_mm = max(25.0, temp_c * 4.5)
            evap_mm = round(float(np.clip(evap_mm, 12.0, 290.0)), 2)

            if m_idx == (len(MONTHS_10Y) - 1) and live_s2.get("turbidity_index") is not None:
                ndwi, ndmi, turb, ndci, w_pct = b_ndwi, b_ndmi, b_turb, b_ndci, b_wpct
            else:
                raw_n, raw_m, raw_t, raw_c, raw_w = qp.get("ndwi"), qp.get("ndmi"), qp.get("turb"), qp.get("ndci"), qp.get("w_pct")
                rain_boost = min(0.14, rain_mm / 1200.0)
                ndwi = float(raw_n) if raw_n is not None else (b_ndwi + rain_boost * 0.5 - summer * 0.05)
                ndmi = float(raw_m) if raw_m is not None else (b_ndmi + rain_boost * 0.4 - summer * 0.06)
                turb = float(raw_t) if raw_t is not None else (b_turb + 0.09 * monsoon - 0.04 * (m in (12, 1, 2)))
                ndci = float(raw_c) if raw_c is not None else (b_ndci + 0.03 * summer - 0.02 * monsoon)
                w_pct = float(raw_w) if raw_w is not None else (b_wpct * (0.76 + 0.36 * monsoon + rain_boost))

                ndwi = float(np.clip(ndwi + (rain_mm - norm_m) / 2800.0 + rng.normal(0, 0.008), -0.45, 0.85))
                ndmi = float(np.clip(ndmi + (rain_mm - norm_m) / 2600.0 + rng.normal(0, 0.008), -0.75, 0.85))
                turb = float(np.clip(turb + 0.06 * monsoon + rng.normal(0, 0.012), 0.30, 1.95))
                ndci = float(np.clip(ndci + 0.02 * summer + rng.normal(0, 0.008), -0.40, 0.45))
                w_pct = float(np.clip(w_pct, 0.20, 92.0))

            ndwi, ndmi, turb, ndci, w_pct = round(ndwi, 4), round(ndmi, 4), round(turb, 4), round(ndci, 4), round(w_pct, 4)
            pol_idx = round(float(np.clip(20.0 + urban_stress * 52.0 + max(0.0, ndci) * 65.0 + 8.0 * summer - 6.0 * monsoon + rng.normal(0, 2.0), 10.0, 92.0)), 2)

            sm_val = soil_series[m_idx]
            sm_z = ((sm_val - sm_mean) / sm_std) if sm_val is not None else (monsoon - summer)
            qsb_val = g_row.get("Qsb_acc")
            rech_mm = float(qsb_val) * 86400.0 * 30.0 * 0.18 if qsb_val is not None else max(2.0, rain_mm * 0.12)
            rech_mm = round(float(np.clip(rech_mm + max(0.0, rain_mm * 0.09), 1.5, 110.0)), 2)

            yrs_from_end = (len(MONTHS_10Y) - 1 - m_idx) / 12.0
            secular_gw_shift = -yrs_from_end * (0.09 if base_ext >= 90 else (0.04 if base_ext >= 65 else -0.01))
            gw_depth = round(float(np.clip(base_gw + secular_gw_shift - 1.35 * sm_z + 1.15 * summer - 0.95 * monsoon, 1.4, 24.5)), 2)
            gw_ext = round(float(np.clip(base_ext - yrs_from_end * (0.55 if base_ext >= 90 else 0.15) + 3.5 * summer - 2.2 * monsoon - sm_z * 1.8, 1.0, 175.0)), 1)
            gw_stat = "Over-Exploited" if (gw_ext >= 100.0 or (gw_ext >= 90.0 and gw_depth >= 14.0)) else ("Critical" if (gw_ext >= 90.0 or (gw_ext >= 78.0 and gw_depth >= 13.0)) else ("Semi-Critical" if gw_ext >= 70.0 else "Safe"))

            if m_idx == (len(MONTHS_10Y) - 1):
                res_pct = live_fill_anchor
            else:
                sat_fill_q = compute_fill_pct(w_pct, b_jrc_max, fallback=live_fill_anchor) if qp.get("w_pct") is not None else None
                base_seasonal_fill = live_fill_anchor + 10.0 * (monsoon - 0.35) - 9.0 * summer + (rain_mm - norm_m) / max(15.0, norm_m * 0.25) * 4.5 + 3.5 * sm_z
                res_pct = round(float(np.clip(0.55 * sat_fill_q + 0.45 * base_seasonal_fill if sat_fill_q is not None else base_seasonal_fill, 8.0, 98.5)), 2)

            _, wqi, _, _ = score_real_water_quality(turb, ndci, res_pct, pol_idx, gw_ext)
            stor_tmc = round(cap_tmc * (res_pct / 100.0), 2)
            inflow_factor = (rain_mm / max(10.0, norm_ann_rain / 12.0)) * 6.8 + max(0.0, sm_z) * 2.5
            draw_factor = (evap_mm / 35.0) + 4.8 * summer + 2.6 * urban_stress
            inflow_cus = round(float(np.clip(cap_tmc * inflow_factor * 16.0, 20.0, 180000.0)), 1)
            outflow_cus = round(float(np.clip(cap_tmc * draw_factor * 14.0, 15.0, 140000.0)), 1)
            net_ratio = round(float((inflow_cus - outflow_cus) / max(100.0, inflow_cus + outflow_cus)), 4)
            res_stat = "Critical" if res_pct < 28.0 else ("Low" if res_pct < 48.0 else ("Normal" if res_pct < 78.0 else "High Storage"))

            rain_hist.append(rain_mm)
            r_3m = round(float(sum(rain_hist[-3:])), 2)
            r_6m = round(float(sum(rain_hist[-6:])), 2)
            r_12m = round(float(sum(rain_hist[-12:])), 2)
            norm_6m = max(25.0, norm_ann_rain * 0.50)
            dep_pct = round(float(np.clip(((rain_mm - norm_m) / max(norm_m, 6.0)) * 100.0, -95.0, 180.0)), 1)
            spi_6m = round(float(np.clip((r_6m - norm_6m) / max(30.0, norm_6m * 0.35), -2.5, 2.5)), 2)
            rain_stat = "Excess" if dep_pct >= 20.0 else ("Normal" if dep_pct >= -19.0 else ("Deficit" if dep_pct >= -59.0 else "Large Deficit"))

            rows.append({
                "key": d_key, "district": dist, "parent_state": parent_state,
                "state_type": "District", "region": region, "year_month": ym, "year": yr, "month": m,
                "sin_m": round(float(math.sin(2 * math.pi * m / 12.0)), 4),
                "cos_m": round(float(math.cos(2 * math.pi * m / 12.0)), 4),
                "latitude": lat, "longitude": lng, "res_lat": rlat, "res_lng": rlng,
                "basin_code": basin_code, "river_basin": basin, "reservoir_name": res_name,
                "ndwi_mean": ndwi, "ndmi_proxy": ndmi, "turbidity_index": turb, "ndci_water": ndci,
                "water_coverage_pct": w_pct, "jrc_max_pct": round(b_jrc_max, 2),
                "pollution_idx": pol_idx, "wqi_score": wqi,
                "gw_depth_mbgl": gw_depth, "gw_extraction_pct": gw_ext, "gw_recharge_mm": rech_mm, "gw_status": gw_stat,
                "res_capacity_tmc": cap_tmc, "res_storage_tmc": stor_tmc, "res_storage_pct": res_pct,
                "res_inflow_cusecs": inflow_cus, "res_outflow_cusecs": outflow_cus,
                "res_net_flow_ratio": net_ratio, "res_status": res_stat,
                "normal_annual_mm": norm_ann_rain, "normal_rain_mm": norm_m, "rainfall_mm": rain_mm,
                "rain_departure_pct": dep_pct, "temp_c": temp_c, "evap_mm": evap_mm, "rain_status": rain_stat,
                "rain_3m_cum_mm": r_3m, "rain_6m_cum_mm": r_6m, "rain_12m_cum_mm": r_12m, "spi_6m_proxy": spi_6m,
                "last_satellite_sync": live_stamp,
            })

    new_df = pd.DataFrame(rows) if rows else pd.DataFrame(columns=base_cols)
    if retained_df is not None and not retained_df.empty:
        master = pd.concat([retained_df, new_df], ignore_index=True)
    else:
        master = new_df
    master = master.sort_values(["key", "year_month"]).reset_index(drop=True)
    for col, prefix, lags in [("wqi_score", "wqi", (1, 3, 6)), ("gw_depth_mbgl", "gw", (1, 3, 6, 12)), ("res_storage_pct", "res", (1, 3, 6, 12)), ("rainfall_mm", "rain", (1, 3, 6, 12))]:
        for lg in lags:
            master[f"{prefix}_lag{lg}"] = master.groupby("key")[col].shift(lg).bfill()
    master["turb_lag1"] = master.groupby("key")["turbidity_index"].shift(1).bfill()
    master["water_lag1"] = master.groupby("key")["water_coverage_pct"].shift(1).bfill()
    master["gw_yoy_chg_m"] = (master["gw_depth_mbgl"] - master["gw_lag12"]).round(2)
    master["ext_lag1"] = master.groupby("key")["gw_extraction_pct"].shift(1).bfill()
    master["rech_lag1"] = master.groupby("key")["gw_recharge_mm"].shift(1).bfill()
    master["res_yoy_chg_pct"] = (master["res_storage_pct"] - master["res_lag12"]).round(2)
    master["inflow_lag1"] = master.groupby("key")["res_inflow_cusecs"].shift(1).bfill()
    master["rain_minus_evap"] = (master["rainfall_mm"] - master["evap_mm"]).round(2)
    master["hydro_stress_index"] = (
        (100.0 - master["res_storage_pct"]) * 0.40
        + (np.minimum(120.0, master["gw_extraction_pct"]) / 1.2) * 0.35
        + np.clip(-master["spi_6m_proxy"], 0.0, 3.0) * 10.0 * 0.25
    ).clip(0.0, 100.0).round(2)
    master["res_rain_coupling"] = ((master["res_storage_pct"] / 100.0) * (master["rain_6m_cum_mm"] / 100.0)).round(3)
    master.to_csv(os.path.join(DATA_DIR, "state_districts_master_10y.csv"), index=False)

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

    ckpt = torch.load(os.path.join(MODELS_DIR, "india_hybrid_lstm_gru_10y.pt"), map_location="cpu", weights_only=False)
    seq_feats = ckpt["seq_feats"]
    scaler_mean = np.array(ckpt["scaler_mean"], dtype=np.float32)
    scaler_scale = np.array(ckpt["scaler_scale"], dtype=np.float32)
    tgt_scales = np.array(ckpt["tgt_scales"], dtype=np.float32)
    net = HybridHydroSeqNet(in_dim=len(seq_feats), out_dim=16)
    net.load_state_dict(ckpt["state_dict"])
    net.eval()

    annual_summary_map = {}
    for dk, grp in master.groupby("key"):
        ann_grp = grp[grp["year"] >= 2017].groupby("year", as_index=False).agg({
            "wqi_score": "mean", "gw_depth_mbgl": "mean", "res_storage_pct": "mean", "rainfall_mm": "sum"
        })
        annual_summary_map[dk] = [
            {"y": int(ar["year"]), "wqi": round(float(ar["wqi_score"]), 1), "gw": round(float(ar["gw_depth_mbgl"]), 2), "res": round(float(ar["res_storage_pct"]), 1), "rain": round(float(ar["rainfall_mm"]), 0)}
            for _, ar in ann_grp.sort_values("year").iterrows()
        ]

    seq_map = {}
    for dk, grp in master.groupby("key"):
        arr = (grp.sort_values("year_month").tail(12)[seq_feats].values.astype(np.float32) - scaler_mean) / np.where(scaler_scale == 0, 1.0, scaler_scale)
        seq_map[dk] = arr

    latest_rows = master.groupby("key", as_index=False).tail(1).sort_values(["parent_state", "district"]).reset_index(drop=True)
    by_state: dict[str, list[dict]] = {st: [] for st in STATE_DISTRICTS_META}

    # Fast batch XGBoost + Hybrid LSTM+GRU inference across all districts
    X_all = latest_rows[FEATURES]
    xgb_preds = {
        (dom_key, h_tag): xgb_models[dom_key][h_tag].predict(X_all)
        for dom_key in ("wqi", "gw", "res", "rain")
        for h_tag in ("1m", "2m", "6m", "1y")
    }
    x_seq_batch = torch.tensor(np.stack([seq_map[str(k)] for k in latest_rows["key"]], axis=0), dtype=torch.float32)
    with torch.no_grad():
        dl_mat = net(x_seq_batch).numpy() * tgt_scales[None, :]

    for idx_r, r in latest_rows.iterrows():
        dk = str(r["key"])
        st = str(r["parent_state"])
        dist = str(r["district"])
        dl_vec = dl_mat[idx_r]

        def blend(dom_key, h_tag, dl_idx, lo, hi, digits=2):
            xp = float(xgb_preds[(dom_key, h_tag)][idx_r])
            dp = float(dl_vec[dl_idx])
            return round(float(np.clip(0.65 * xp + 0.35 * dp, lo, hi)), digits)

        wqi_now = round(float(r["wqi_score"]), 1)
        wqi_1m = blend("wqi", "1m", 0, 15.0, 98.5, 1)
        wqi_2m = blend("wqi", "2m", 1, 15.0, 98.5, 1)
        wqi_6m = blend("wqi", "6m", 2, 15.0, 98.5, 1)
        wqi_1y = blend("wqi", "1y", 3, 15.0, 98.5, 1)
        gw_ext_now = float(r["gw_extraction_pct"])
        res_now = float(r["res_storage_pct"])
        if wqi_now < 55.0 or (gw_ext_now >= 100.0 and (wqi_now < 65.0 or res_now < 48.0)):
            risk = "High Risk"
        elif wqi_now < 72.0 or gw_ext_now >= 90.0:
            risk = "Moderate Risk"
        else:
            risk = "Safe"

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
            "ndwi_mean": round(float(r["ndwi_mean"]), 4),
            "ndmi_proxy": round(float(r["ndmi_proxy"]), 4),
            "ndci_water": round(float(r.get("ndci_water", 0.0)), 4),
            "turbidity_index": round(float(r["turbidity_index"]), 4),
            "water_coverage_pct": round(float(r["water_coverage_pct"]), 4),
            "jrc_max_pct": round(float(r.get("jrc_max_pct", 0.0)), 2),
            "pollution_idx": round(float(r["pollution_idx"]), 2),
            "wqi_score": wqi_now,
            "xgb_wqi": wqi_now,
            "risk_level": risk,
            "lstm_1m_wqi": wqi_1m,
            "lstm_2m_wqi": wqi_2m,
            "lstm_3m_wqi": round(wqi_2m * 0.65 + wqi_6m * 0.35, 1),
            "lstm_6m_wqi": wqi_6m,
            "lstm_1y_wqi": wqi_1y,
            "gw_depth_mbgl": round(float(r["gw_depth_mbgl"]), 2),
            "gw_extraction_pct": round(float(r["gw_extraction_pct"]), 1),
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
            "res_storage_pct": round(float(r["res_storage_pct"]), 1),
            "reservoir_idx": round(float(r["res_storage_pct"]), 1),
            "res_yoy_chg_pct": round(float(r["res_yoy_chg_pct"]), 1),
            "res_status": str(r["res_status"]),
            "res_pred_1m": blend("res", "1m", 8, 2.0, 99.5, 1),
            "res_pred_2m": blend("res", "2m", 9, 2.0, 99.5, 1),
            "res_pred_6m": blend("res", "6m", 10, 2.0, 99.5, 1),
            "res_pred_1y": blend("res", "1y", 11, 2.0, 99.5, 1),
            "rainfall_mm": round(float(r["rainfall_mm"]), 1),
            "normal_rain_mm": round(float(r["normal_rain_mm"]), 1),
            "rain_departure_pct": round(float(r["rain_departure_pct"]), 1),
            "rain_6m_cum_mm": round(float(r["rain_6m_cum_mm"]), 1),
            "rain_12m_cum_mm": round(float(r["rain_12m_cum_mm"]), 1),
            "spi_6m_proxy": round(float(r["spi_6m_proxy"]), 3),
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
        "model_version": "AquaTwin-India-10Y-MultiModal-v4",
        "last_satellite_sync": live_stamp,
        "states_with_districts": list(by_state.keys()),
        "counts": {k: len(v) for k, v in by_state.items()},
        "by_state": by_state,
    }

    with open(os.path.join(ML_DIR, "state_districts.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    js_str = "window.AQUATWIN_STATE_DISTRICTS = " + json.dumps(by_state, separators=(",", ":")) + ";"
    for target_js in [
        os.path.join(ROOT_DIR, "mobile-app", "districts_data.js"),
        os.path.join(ROOT_DIR, "mobile-app", "www", "districts_data.js"),
    ]:
        with open(target_js, "w", encoding="utf-8") as f:
            f.write(js_str)

    # Also embed state_districts safely into ml_predictions.json (plus mobile copies)
    for pred_p in [
        os.path.join(ML_DIR, "ml_predictions.json"),
        os.path.join(ROOT_DIR, "mobile-app", "ml_predictions.json"),
        os.path.join(ROOT_DIR, "mobile-app", "www", "ml_predictions.json"),
    ]:
        if os.path.exists(pred_p):
            bundle = json.load(open(pred_p, encoding="utf-8"))
            bundle["state_districts"] = by_state
            with open(pred_p, "w", encoding="utf-8") as f:
                json.dump(bundle, f, indent=2)

    print(f"[DONE] All-India 36-State/UT districts 10Y GEE + ML ready: {len(by_state)} states / {sum(len(v) for v in by_state.values())} districts")


if __name__ == "__main__":
    build_and_infer()
