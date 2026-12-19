"""
AquaTwin AI — Shared Inland GEE Water Engine (Sea-Free All-India Land Masking)
Shared across historical 10Y collection, ML feature preparation, and
1-minute live FastAPI background sync for:
  - All 36 Official Indian States & UTs (28 States + 8 UTs)
  - 790 Official Indian Districts across all 36 States & UTs
"""

from __future__ import annotations

import math
import os
import sys
from typing import Any

import ee

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ml.collect_india_gee_3y import INDIA_STATES_36

# Include all 36 Official Indian States & Union Territories (28 States + 8 UTs)
SEA_TERRITORIES: set[str] = set()
INDIA_STATES_33 = list(INDIA_STATES_36)
ALL_STATES_36 = list(INDIA_STATES_36)

# Verified inland major state reservoirs (non-colliding, high perennial water spread)
STATE_RES_COORDS_OVERRIDE: dict[str, tuple[float, float]] = {
    "Andhra Pradesh": (17.2450, 81.6460),    # Polavaram & Srisailam
    "Arunachal Pradesh": (27.5530, 94.2600), # Lower Subansiri Hydro Reservoir
    "Bihar": (24.8280, 84.1320),             # Indrapuri Barrage (Sone River)
    "Haryana": (30.3125, 77.5750),           # Hathnikund Barrage (Yamuna)
    "Sikkim": (27.1693, 88.5233),            # Teesta-Rangeet Confluence
}

# Verified inland reservoir coordinates (each inside its real district polygon with open water)
DISTRICT_RES_COORDS_OVERRIDE: dict[tuple[str, str], tuple[float, float]] = {
    ("Telangana", "Adilabad"): (19.6459, 78.6777),                    # Sathnala Reservoir
    ("Telangana", "Hanumakonda"): (17.9975, 79.4211),                 # Dharmasagar Reservoir
    ("Telangana", "Hyderabad"): (17.3580, 78.4520),                 # Mir Alam Tank & Musi Core (px=838, strictly urban)
    ("Telangana", "Jagtial"): (18.9580, 79.0930),                     # Dharmapuri Godavari & SRSP
    ("Telangana", "Jangaon"): (17.8628, 79.3605),                     # Ghanpur & Salivagu Reservoir
    ("Telangana", "Jayashankar Bhupalpally"): (18.6650, 80.3200),     # Medigadda / Kaleshwaram Barrage
    ("Telangana", "Narayanpet"): (16.3693, 77.6581),                  # Bhima-Krishna & Sangambanda
    ("Telangana", "Nirmal"): (19.0306, 78.2241),                      # SRSP North & Kaddam
    ("Telangana", "Siddipet"): (17.9880, 78.7580),                    # Mallanna Sagar & Ranganayaka
    ("Telangana", "Warangal"): (17.9616, 79.8994),                    # Pakhal & Narsampet Lakes
    ("Telangana", "Yadadri Bhuvanagiri"): (17.5680, 78.9020),         # Baswapur & Gandhamalla
    ("Andhra Pradesh", "Alluri Sitharama Raju"): (17.9340, 81.7920),  # Donkarayi & Upper Sileru
    ("Andhra Pradesh", "Anakapalli"): (17.9740, 82.9760),             # Raiwada Reservoir
    ("Andhra Pradesh", "Ananthapuramu"): (14.8669, 77.3999),          # Mid Pennar Reservoir
    ("Andhra Pradesh", "Annamayya"): (14.0410, 78.5120),              # Veligallu Reservoir
    ("Andhra Pradesh", "Bapatla"): (16.1550, 80.8200),                # Krishna Vellaturu & Kommamur
    ("Andhra Pradesh", "Chittoor"): (13.5066, 79.3733),               # Krishnapuram & Kalangi (px=128)
    ("Andhra Pradesh", "Dr. B.R. Ambedkar Konaseema"): (16.7150, 81.8950), # Gautami Godavari (Kothapeta, px=10278)
    ("Andhra Pradesh", "Eluru"): (17.0180, 80.9620),                  # Tammileru Reservoir (px=1027)
    ("Andhra Pradesh", "Guntur"): (16.5780, 80.3600),                 # Vaikuntapuram & Amaravati (px=6155)
    ("Andhra Pradesh", "Krishna"): (16.0580, 80.9160),                # Puligadda Inland Aqueduct
    ("Andhra Pradesh", "Nandyal"): (15.7200, 78.5780),                # Velugodu & Telugu Ganga (px=25267)
    ("Andhra Pradesh", "Sri Sathya Sai"): (14.5580, 77.9680),         # Pennar Ahobilam (PABR)
    ("Andhra Pradesh", "Tirupati"): (13.6530, 79.2950),               # Kalyani Dam (Tirupati, px=568)
    ("Andhra Pradesh", "West Godavari"): (16.4650, 81.7050),          # Vasishta Godavari Inland (px=12092)
}


def build_inland_mask() -> ee.Image:
    """Fast O(1) India land mask: -1.2 km mainland buffer + -150 m tight buffer for islands/Puducherry enclaves."""
    lsib = ee.FeatureCollection("USDOS/LSIB_SIMPLE/2017").filter(ee.Filter.eq("country_na", "India"))
    painted = ee.Image.constant(0).byte().paint(lsib, 1)
    mainland = painted.focalMin(radius=1200, units="meters").eq(1)
    enclave_geom = ee.Geometry.MultiPolygon([
        ee.Geometry.Rectangle([92.0, 6.5, 94.2, 14.0]).coordinates(),   # Andaman & Nicobar
        ee.Geometry.Rectangle([71.5, 8.0, 74.2, 12.6]).coordinates(),   # Lakshadweep
        ee.Geometry.Rectangle([79.6, 10.8, 80.0, 12.1]).coordinates(),  # Puducherry & Karaikal
        ee.Geometry.Rectangle([75.45, 11.65, 75.60, 11.78]).coordinates(),  # Mahe
        ee.Geometry.Rectangle([82.15, 16.68, 82.30, 16.80]).coordinates(),  # Yanam
    ])
    enclave_mask = ee.Image.constant(0).byte().paint(ee.FeatureCollection([ee.Feature(enclave_geom)]), 1).eq(1)
    islands_tight = painted.focalMin(radius=150, units="meters").eq(1).And(enclave_mask)
    return mainland.Or(islands_tight)


def prep_s2_clear(img: ee.Image) -> ee.Image:
    scl = img.select("SCL")
    # Exclude cloud shadow (3), medium/high cloud (8,9), thin cirrus (10), snow/ice clouds (11)
    clear = scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10)).And(scl.neq(11))
    return img.updateMask(clear)


def build_water_masked_s2_image(
    fc_res: ee.FeatureCollection,
    inland_mask: ee.Image,
    start_str: str,
    end_str: str,
) -> tuple[ee.Image, ee.ImageCollection]:
    """Build water-only optical turbidity/chlorophyll/NDWI + JRC max_extent layers."""
    s2_col = (
        ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
        .filterBounds(fc_res)
        .filterDate(start_str, end_str)
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 45))
        .map(prep_s2_clear)
    )
    s2 = s2_col.median().updateMask(inland_mask)
    jrc = ee.Image("JRC/GSW1_4/GlobalSurfaceWater").updateMask(inland_mask)
    jrc_valid = jrc.select("max_extent").gt(0)

    # Strict open surface water excluding green paddy/weed canopy (NDVI < 0.15)
    mndwi = s2.normalizedDifference(["B3", "B11"]).rename("mndwi")
    ndwi = s2.normalizedDifference(["B3", "B8"]).rename("ndwi")
    ndvi = s2.normalizedDifference(["B8", "B4"]).rename("ndvi")
    open_water = mndwi.gt(0.0).And(ndwi.gt(-0.05)).And(ndvi.lt(0.15))
    water_in_jrc = open_water.And(jrc_valid)

    b3 = s2.select("B3").toFloat()
    b4 = s2.select("B4").toFloat()
    b5 = s2.select("B5").toFloat()
    b8 = s2.select("B8").toFloat()
    b11 = s2.select("B11").toFloat()

    ndwi_w = b3.subtract(b8).divide(b3.add(b8).add(1e-6)).updateMask(open_water).rename("ndwi_mean")
    ndmi_w = b8.subtract(b11).divide(b8.add(b11).add(1e-6)).updateMask(inland_mask).rename("ndmi_proxy")
    turb_w = b4.divide(b3.add(1.0)).updateMask(open_water).rename("turbidity_index")
    ndti_w = b4.subtract(b3).divide(b4.add(b3).add(1e-6)).updateMask(open_water).rename("ndti_water")
    ndci_w = b5.subtract(b4).divide(b5.add(b4).add(1e-6)).updateMask(open_water).rename("ndci_water")
    cur_water_pct = water_in_jrc.unmask(0).updateMask(inland_mask).multiply(100.0).rename("water_coverage_pct")
    jrc_max_pct = jrc_valid.unmask(0).updateMask(inland_mask).multiply(100.0).rename("jrc_max_pct")

    stacked = ee.Image.cat([ndwi_w, ndmi_w, turb_w, ndti_w, ndci_w, cur_water_pct, jrc_max_pct])
    return stacked, s2_col


def compute_fill_pct(cur_water_pct: float | None, jrc_max_pct: float | None, fallback: float = 65.0) -> float:
    cw = float(cur_water_pct) if cur_water_pct is not None and math.isfinite(float(cur_water_pct)) else None
    jm = float(jrc_max_pct) if jrc_max_pct is not None and math.isfinite(float(jrc_max_pct)) else None
    if cw is None or jm is None or jm < 0.2:
        return round(float(max(8.0, min(98.5, fallback))), 1)
    fill = min(100.0, (cw / max(0.35, jm)) * 100.0)
    return round(float(max(8.0, min(98.5, fill))), 1)


def compute_surface_water_ratio(
    cur_water_pct: float | None,
    jrc_max_pct: float | None,
    ndwi_mean: float = 0.0,
    fallback: float = 60.0,
) -> float:
    cw = float(cur_water_pct) if cur_water_pct is not None and math.isfinite(float(cur_water_pct)) else None
    jm = float(jrc_max_pct) if jrc_max_pct is not None and math.isfinite(float(jrc_max_pct)) else None
    if cw is not None and jm is not None and jm >= 0.2:
        return round(float(max(2.0, min(100.0, (cw / max(0.35, jm)) * 100.0))), 1)
    if cw is not None:
        nd = float(ndwi_mean) if ndwi_mean is not None and math.isfinite(float(ndwi_mean)) else 0.0
        return round(float(max(2.0, min(100.0, cw * 7.5 + (nd + 0.3) * 30.0))), 1)
    return round(float(max(2.0, min(100.0, fallback))), 1)


def score_real_water_quantity(
    fill_pct: float,
    water_pct: float = 3.5,
    jrc_max_pct: float = 0.0,
    ndwi_mean: float = 0.0,
    gw_ext: float = 48.0,
    gw_depth: float = 8.0,
    spi_6m: float = 0.0,
    rain_dep: float = 0.0,
) -> tuple[str, float, str, str]:
    """Hydrological Water Quantity Index (0-100) from Reservoir %, Surface Water spread, Groundwater reserve & Rainfall."""
    res_p = max(2.0, min(100.0, float(fill_pct)))
    surf_p = compute_surface_water_ratio(water_pct, jrc_max_pct, ndwi_mean, res_p)
    gw_ext_f = max(0.0, float(gw_ext))
    gw_d_f = max(0.5, float(gw_depth))
    gw_avail = max(5.0, min(100.0, 100.0 - max(0.0, gw_ext_f - 20.0) * 0.72 - max(0.0, gw_d_f - 5.0) * 1.4))
    dep_clamped = max(-70.0, min(70.0, float(rain_dep)))
    rn_avail = max(8.0, min(100.0, 62.0 + float(spi_6m) * 12.0 + dep_clamped * 0.14))

    qty = round(max(12.0, min(98.0, 0.35 * res_p + 0.25 * surf_p + 0.25 * gw_avail + 0.15 * rn_avail)), 1)

    if gw_ext_f >= 100.0 or res_p < 35.0 or qty < 48.0:
        status = "Water Deficit"
    elif res_p < 55.0 or surf_p < 50.0 or float(water_pct) < 1.2 or qty < 64.0 or gw_ext_f >= 80.0:
        status = "Low Water"
    else:
        status = "Normal"

    if qty < 48.0 or (gw_ext_f >= 100.0 and res_p < 55.0):
        risk = "High Risk"
    elif qty < 64.0 or gw_ext_f >= 85.0:
        risk = "Moderate Risk"
    else:
        risk = "Low Risk"

    if gw_ext_f >= 100.0 and res_p < 45.0:
        rec = "Acute quantity crisis: enforce borewell extraction caps, emergency reservoir allocation & urban recharge shafts."
    elif gw_ext_f >= 100.0:
        rec = "Groundwater over-extraction (>100%): regulate pumping, mandate rainwater harvesting & expand aquifer recharge."
    elif status == "Water Deficit":
        rec = "Severe storage/surface deficit: curtail non-essential outflows & activate conjunctive surface-GW conservation."
    elif status == "Low Water":
        rec = "Below-normal storage & surface spread: optimize canal scheduling & prioritize check-dam retention."
    else:
        rec = "Reservoir storage, surface water spread & aquifer reserves are within healthy quantity targets."

    return status, qty, risk, rec


def score_real_water_quality(
    turb: float = 0.72,
    ndci: float = -0.05,
    fill_pct: float = 65.0,
    poll_idx: float = 40.0,
    gw_ext: float = 48.0,
    water_pct: float = 3.5,
    jrc_max_pct: float = 0.0,
    ndwi_mean: float = 0.0,
    gw_depth: float = 8.0,
    spi_6m: float = 0.0,
    rain_dep: float = 0.0,
) -> tuple[str, float, str, str]:
    """Compatibility wrapper returning unified Water Quantity Index, Deficit status, risk & action."""
    return score_real_water_quantity(
        fill_pct=fill_pct,
        water_pct=water_pct,
        jrc_max_pct=jrc_max_pct,
        ndwi_mean=ndwi_mean,
        gw_ext=gw_ext,
        gw_depth=gw_depth,
        spi_6m=spi_6m,
        rain_dep=rain_dep,
    )
