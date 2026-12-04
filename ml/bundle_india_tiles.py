import json
import math
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TILE_ROOT = os.path.join(ROOT, "mobile-app", "www", "tiles")
SAT_DIR = os.path.join(TILE_ROOT, "sat")
LBL_DIR = os.path.join(TILE_ROOT, "lbl")
os.makedirs(SAT_DIR, exist_ok=True)
os.makedirs(LBL_DIR, exist_ok=True)


def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return xtile, ytile


# India bounding box: lat 6.0..37.5, lon 68.0..97.5 -> bundle zooms 3, 4, 5 completely + core zoom 6
JOBS = []
for z in (3, 4, 5, 6):
    x1, y2 = deg2num(6.0, 68.0, z)
    x2, y1 = deg2num(37.5, 97.5, z)
    for x in range(min(x1, x2), max(x1, x2) + 1):
        for y in range(min(y1, y2), max(y1, y2) + 1):
            JOBS.append(("sat", z, y, x, f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"))
            JOBS.append(("lbl", z, y, x, f"https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"))


def fetch_tile(job):
    kind, z, y, x, url = job
    base = SAT_DIR if kind == "sat" else LBL_DIR
    ext = "jpg" if kind == "sat" else "png"
    out = os.path.join(base, str(z), str(y), f"{x}.{ext}")
    if os.path.exists(out) and os.path.getsize(out) > 200:
        return "cached"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "AquaTwinAI/1.162"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = resp.read()
    if data:
        with open(out, "wb") as f:
            f.write(data)
        return "fetched"
    return "empty"


def main():
    print(f"[TILES] Checking/fetching {len(JOBS)} Pan-India Esri z4-z6 tiles...")
    ok = 0
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(fetch_tile, j) for j in JOBS]
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res in ("cached", "fetched"):
                    ok += 1
            except Exception:
                pass

    sat_list, lbl_list = [], []
    for folder, lst in [(SAT_DIR, sat_list), (LBL_DIR, lbl_list)]:
        for root_dir, _, files in os.walk(folder):
            for fn in files:
                if fn.lower().endswith((".png", ".jpg")):
                    rel = os.path.relpath(os.path.join(root_dir, fn), folder).replace("\\", "/")
                    key = os.path.splitext(rel)[0]
                    lst.append(key)

    sat_list.sort()
    lbl_list.sort()
    manifest = "window.__AT_LOCAL_TILES__=" + json.dumps({"sat": sat_list, "lbl": lbl_list}, separators=(",", ":")) + ";"

    for dst in [
        os.path.join(TILE_ROOT, "manifest.js"),
        os.path.join(ROOT, "mobile-app", "tiles", "manifest.js"),
    ]:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8") as f:
            f.write(manifest)

    print(f"[DONE] Bundled All-India offline manifest: {len(sat_list)} sat tiles + {len(lbl_list)} lbl tiles ({ok}/{len(JOBS)} z4-z6 verified)")


if __name__ == "__main__":
    main()
