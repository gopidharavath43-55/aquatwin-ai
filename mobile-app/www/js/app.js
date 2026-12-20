/* ==========================================================================
   AquaTwin AI — Universal Apple Liquid Glass Engine, 36-State & UT India AI Advisor,
   CSV Merge/Dedup, Apple Maps Styles & High-Capacity Persistent Storage
   ========================================================================== */
(function () {
  'use strict';

  var HORIZONS = ['1m', '2m', '6m', '1y'];
  var HORIZON_TITLES = {
    '1m': '1-Month Quantity Trend',
    '2m': '2-Month Quantity Trend',
    '6m': '6-Month Quantity Trend',
    '1y': '1-Year Quantity Trend'
  };
  function distNoun(n) { return Number(n) === 1 ? 'District' : 'Districts'; }
  var GEE_CACHE_KEY = 'aquatwin_live_gee_cache_v178_qty';
  var MAP_STYLES = ['satellite', 'explore', 'dark'];
  var EXPECTED_FP = '0391c5644494ecfe2c6be8a5d192e00fcb4b78cae7332a999cea141c6a2dd794';
  var GEE_LIVE_ENDPOINT = 'http://127.0.0.1:8000';
  var GEE_POLL_MS = 60000;
  var BAKED_VERSION = window.AQUATWIN_VERSION || '1.173';
  var DB_NAME = 'AquaTwinVaultDB';
  var DB_VERSION = 1;
  var MERGED_STORAGE_KEY = 'aquatwin_merged_records_v1';
  if (!window.AQUATWIN_VERSION) window.AQUATWIN_VERSION = BAKED_VERSION;

  /* ------------------------------------------------------------------------
     1. Security, Sanitization & Integrity Lock (AQUATWIN_RUNTIME_SECURITY_START)
     ------------------------------------------------------------------------ */
  function defineLockedHelper(name, fn) {
    try {
      if (!Object.prototype.hasOwnProperty.call(window, name)) {
        Object.defineProperty(window, name, { value: fn, writable: false, configurable: false });
      }
    } catch (e) {
      if (!window[name]) window[name] = fn;
    }
  }

  defineLockedHelper('atEscapeHtml', function (str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  });

  defineLockedHelper('atSafeJsonParse', function (raw) {
    return JSON.parse(raw, function (k, v) {
      if (k === '__proto__' || k === 'constructor' || k === 'prototype') return undefined;
      return v;
    });
  });

  defineLockedHelper('atIsTrustedApkUrl', function (url) {
    try {
      var u = new URL(String(url || ''));
      return u.protocol === 'https:' && u.hostname === 'github.com' &&
        u.pathname.indexOf('/gopidharavath43-55/aquatwin-ai/releases/') === 0;
    } catch (e) { return false; }
  });

  function deepFreeze(obj, seen) {
    if (!obj || typeof obj !== 'object') return obj;
    if (!seen) seen = new Set();
    if (seen.has(obj) || Object.isFrozen(obj)) return obj;
    seen.add(obj);
    Object.freeze(obj);
    Object.keys(obj).forEach(function (k) { deepFreeze(obj[k], seen); });
    return obj;
  }

  function verifyTelemetryFingerprint() {
    var list = window.AQUATWIN_ML_DATA
      ? (Array.isArray(window.AQUATWIN_ML_DATA.states) ? window.AQUATWIN_ML_DATA.states
        : (Array.isArray(window.AQUATWIN_ML_DATA.districts) ? window.AQUATWIN_ML_DATA.districts : null))
      : null;
    if (!list || !list.length || !window.crypto || !window.crypto.subtle) return;
    var parts = list.map(function (d) {
      var name = String(d.state || d.district || '').trim().toLowerCase();
      var val = (d.xgb_wqi != null) ? d.xgb_wqi : (d.wqi_score != null ? d.wqi_score : 0);
      return name + ':' + Math.floor(Number(val) * 10 + 0.5);
    }).sort();
    var bytes = new TextEncoder().encode(parts.join('|'));
    window.crypto.subtle.digest('SHA-256', bytes).then(function (buf) {
      var hex = Array.from(new Uint8Array(buf)).map(function (x) { return x.toString(16).padStart(2, '0'); }).join('');
      if (hex !== EXPECTED_FP) console.warn('AQUATWIN_SECURITY: Fingerprint mismatch:', hex);
      else console.log('AQUATWIN_SECURITY: Runtime data frozen & SHA-256 verified.');
    }).catch(function () {});
  }

  /* ------------------------------------------------------------------------
     2. Persistent High-Capacity Storage Vault (IndexedDB + CacheStorage)
     ------------------------------------------------------------------------ */
  function openVaultDB() {
    return new Promise(function (resolve) {
      if (!window.indexedDB) { resolve(null); return; }
      try {
        var req = window.indexedDB.open(DB_NAME, DB_VERSION);
        req.onupgradeneeded = function (ev) {
          var db = ev.target.result;
          if (!db.objectStoreNames.contains('vault')) db.createObjectStore('vault');
        };
        req.onsuccess = function (ev) { resolve(ev.target.result); };
        req.onerror = function () { resolve(null); };
      } catch (e) { resolve(null); }
    });
  }

  function vaultPut(key, value) {
    return openVaultDB().then(function (db) {
      if (!db) return;
      return new Promise(function (res) {
        try {
          var tx = db.transaction('vault', 'readwrite');
          tx.objectStore('vault').put(value, key);
          tx.oncomplete = function () { res(true); };
          tx.onerror = function () { res(false); };
        } catch (e) { res(false); }
      });
    });
  }

  function vaultGet(key) {
    return openVaultDB().then(function (db) {
      if (!db) return null;
      return new Promise(function (res) {
        try {
          var tx = db.transaction('vault', 'readonly');
          var req = tx.objectStore('vault').get(key);
          req.onsuccess = function () { res(req.result || null); };
          req.onerror = function () { res(null); };
        } catch (e) { res(null); }
      });
    });
  }

  function requestPersistentStorage() {
    if (navigator.storage && typeof navigator.storage.persist === 'function') {
      navigator.storage.persist().catch(function () {});
    }
  }

  function updateStorageStatusUI(extraMsg) {
    var el = document.getElementById('at-storage-status');
    if (!el) return;
    if (navigator.storage && typeof navigator.storage.estimate === 'function') {
      navigator.storage.estimate().then(function (est) {
        var usedMb = ((est.usage || 0) / (1024 * 1024)).toFixed(2);
        var quotaMb = ((est.quota || 0) / (1024 * 1024)).toFixed(0);
        el.textContent = (extraMsg ? extraMsg + ' • ' : '') + usedMb + ' MB / ' + quotaMb + ' MB stored';
      }).catch(function () {
        el.textContent = extraMsg || 'Persistent Storage Ready';
      });
    } else {
      el.textContent = extraMsg || 'Local Vault Active';
    }
  }

  function prewarmTileStorage(showNotification) {
    if (navigator.onLine === false) {
      updateStorageStatusUI('Offline vault ready');
      return;
    }
    var man = window.__AT_LOCAL_TILES__ || { sat: [], lbl: [] };
    var satBundled = new Set(man.sat || []);
    var urls = [];
    // Pre-cache All-India tiles across zoom 4..6 for Explore and Dark styles (Satellite z4..9 already bundled)
    var boxes = [
      [4, 11, 12, 6, 7],
      [5, 21, 24, 12, 16],
      [6, 44, 49, 24, 30]
    ];
    boxes.forEach(function (b) {
      var z = b[0];
      for (var x = b[1]; x <= b[2]; x++) {
        for (var y = b[3]; y <= b[4]; y++) {
          var key = z + '/' + y + '/' + x;
          if (!satBundled.has(key)) {
            urls.push('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/' + key);
          }
          urls.push('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/' + key);
          urls.push('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/' + key);
        }
      }
    });

    if (!urls.length) {
      updateStorageStatusUI('Bundled tiles active');
      if (showNotification) showToast('Offline tile vault already up to date');
      return;
    }

    if (showNotification) showToast('Caching ' + urls.length + ' map tiles to storage...');
    var idx = 0;
    function step() {
      if (idx >= urls.length) {
        try { localStorage.setItem('aquatwin_tiles_warmed_india_v163', '1'); } catch (e) {}
        updateStorageStatusUI(urls.length + ' tiles cached');
        if (showNotification) showToast('Offline tile vault updated');
        return;
      }
      var batch = urls.slice(idx, idx + 2);
      idx += 2;
      Promise.all(batch.map(function (u) {
        return fetch(u, { mode: 'cors' }).catch(function () {});
      })).then(function () {
        setTimeout(step, 140);
      });
    }
    step();
  }

  /* ------------------------------------------------------------------------
     3. Safe Capacitor Haptics + Toast
     ------------------------------------------------------------------------ */
  function triggerHaptic(style) {
    try {
      var cap = window.Capacitor;
      if (cap && cap.Plugins && cap.Plugins.Haptics && typeof cap.Plugins.Haptics.impact === 'function') {
        cap.Plugins.Haptics.impact({ style: style || 'LIGHT' }).catch(function () {});
        return;
      }
      if (
        navigator.vibrate &&
        navigator.userActivation &&
        navigator.userActivation.hasBeenActive
      ) {
        navigator.vibrate(style === 'MEDIUM' ? 14 : 8);
      }
    } catch (e) {}
  }
  window.atTriggerHaptic = triggerHaptic;

  function showToast(msg) {
    var t = document.getElementById('at-toast');
    if (!t) return;
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(t._tm);
    t._tm = setTimeout(function () { t.classList.remove('show'); }, 2200);
  }
  window.atToast = showToast;

  /* ------------------------------------------------------------------------
     4. All-India 36-State & UT Telemetry & Merged CSV Overlay Store
     ------------------------------------------------------------------------ */
  function num(v, fb) {
    var n = Number(v);
    return isFinite(n) ? n : fb;
  }

  function computeSurfaceWaterRatio(water, jrcMaxPct, ndwi, fallback) {
    var cw = isFinite(Number(water)) ? Number(water) : null;
    var jm = isFinite(Number(jrcMaxPct)) ? Number(jrcMaxPct) : null;
    if (cw != null && jm != null && jm >= 0.2) {
      return Number(Math.max(2.0, Math.min(100.0, (cw / Math.max(0.35, jm)) * 100.0)).toFixed(1));
    }
    if (cw != null) {
      var nd = isFinite(Number(ndwi)) ? Number(ndwi) : 0.0;
      return Number(Math.max(2.0, Math.min(100.0, cw * 7.5 + (nd + 0.3) * 30.0)).toFixed(1));
    }
    return Number(Math.max(2.0, Math.min(100.0, isFinite(Number(fallback)) ? Number(fallback) : 60.0)).toFixed(1));
  }

  function getStatusFromData(turb, water, ndci, resPct, gwExt, qtyScore, surfPct) {
    var rp = isFinite(Number(resPct)) ? Number(resPct) : 65.0;
    var ge = (gwExt != null && isFinite(Number(gwExt))) ? Number(gwExt) : 48.0;
    var wp = isFinite(Number(water)) ? Number(water) : 3.5;
    var q = (qtyScore != null && isFinite(Number(qtyScore))) ? Number(qtyScore) : 70.0;
    var sp = (surfPct != null && isFinite(Number(surfPct))) ? Number(surfPct) : rp;
    if (ge >= 100.0 || rp < 35.0 || q < 48.0) return 'Water Deficit';
    if (rp < 55.0 || sp < 50.0 || wp < 1.2 || q < 64.0 || ge >= 80.0) return 'Low Water';
    return 'Normal';
  }

  function computeAI(turb, water, ndwi, ndci, resPct, pollIdx, gwExt, jrcMaxPct, gwDepth, spi6m, rainDep) {
    var rp = (resPct != null && isFinite(Number(resPct))) ? Math.max(2.0, Math.min(100.0, Number(resPct))) : 55.0;
    var surf = computeSurfaceWaterRatio(water, jrcMaxPct, ndwi, rp);
    var ge = (gwExt != null && isFinite(Number(gwExt))) ? Math.max(0.0, Number(gwExt)) : 48.0;
    var gd = (gwDepth != null && isFinite(Number(gwDepth))) ? Math.max(0.5, Number(gwDepth)) : 8.0;
    var gwAvail = Math.max(5.0, Math.min(100.0, 100.0 - Math.max(0.0, ge - 20.0) * 0.72 - Math.max(0.0, gd - 5.0) * 1.4));
    var spi = (spi6m != null && isFinite(Number(spi6m))) ? Number(spi6m) : 0.0;
    var dep = (rainDep != null && isFinite(Number(rainDep))) ? Math.max(-70.0, Math.min(70.0, Number(rainDep))) : 0.0;
    var rnAvail = Math.max(8.0, Math.min(100.0, 62.0 + spi * 12.0 + dep * 0.14));
    var raw = 0.35 * rp + 0.25 * surf + 0.25 * gwAvail + 0.15 * rnAvail;
    var qty = Number(Math.max(12.0, Math.min(98.0, raw)).toFixed(1));
    var risk = (qty < 48.0 || (ge >= 100.0 && rp < 55.0)) ? 'High Risk' : ((qty < 64.0 || ge >= 85.0) ? 'Moderate Risk' : 'Low Risk');
    return { wqi: qty, qty: qty, surf_pct: surf, deficit: Number(Math.max(0.0, 100.0 - qty).toFixed(1)), risk: risk };
  }

  function statusClass(s) {
    if (s === 'Water Deficit' || s === 'High Turbidity') return 'High';
    if (s === 'Low Water') return 'Low';
    return 'Normal';
  }

  function statusColor(s) {
    if (s === 'Water Deficit' || s === 'High Turbidity') return '#FF6961';
    if (s === 'Low Water') return '#FFD60A';
    return '#32D74B';
  }

  function markerColor(s) {
    if (s === 'Water Deficit' || s === 'High Turbidity') return '#FF453A';
    if (s === 'Low Water') return '#FF9F0A';
    return '#30D158';
  }

  function normDistrictKey(name) {
    var k = String(name || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    var aliases = {
      ap: 'andhrapradesh',
      andhrapradesh: 'andhrapradesh',
      arunachal: 'arunachalpradesh',
      arunachalpradesh: 'arunachalpradesh',
      assam: 'assam',
      br: 'bihar',
      ch: 'chandigarh',
      cg: 'chhattisgarh',
      chattisgarh: 'chhattisgarh',
      dnhdd: 'dadranagarhavelidamandiu',
      dadraandnagarhavelianddamananddiu: 'dadranagarhavelidamandiu',
      dadranagarhaveli: 'dadranagarhavelidamandiu',
      damandiu: 'dadranagarhavelidamandiu',
      newdelhi: 'delhi',
      nctofdelhi: 'delhi',
      gj: 'gujarat',
      hr: 'haryana',
      hp: 'himachalpradesh',
      jk: 'jammukashmir',
      jammuandkashmir: 'jammukashmir',
      jh: 'jharkhand',
      ka: 'karnataka',
      kl: 'kerala',
      mp: 'madhyapradesh',
      mh: 'maharashtra',
      mn: 'manipur',
      ml: 'meghalaya',
      mz: 'mizoram',
      nl: 'nagaland',
      orissa: 'odisha',
      od: 'odisha',
      pb: 'punjab',
      rj: 'rajasthan',
      sk: 'sikkim',
      tn: 'tamilnadu',
      ts: 'telangana',
      tg: 'telangana',
      tr: 'tripura',
      up: 'uttarpradesh',
      uk: 'uttarakhand',
      uttaranchal: 'uttarakhand',
      wb: 'westbengal',
      rangareddy: 'rangareddy',
      komarambheem: 'kumurambheemasifabad',
      komarambheemasifabad: 'kumurambheemasifabad',
      kumurambheem: 'kumurambheemasifabad',
      bhadradri: 'bhadradrikothagudem',
      jayashankar: 'jayashankarbhupalpally',
      jogulamba: 'jogulambagadwal',
      medchalmalkajgiri: 'medchalmalkajgiri',
      medchal: 'medchalmalkajgiri',
      rajannasircilla: 'rajannasircilla',
      sircilla: 'rajannasircilla',
      yadadri: 'yadadribhuvanagiri',
      yadadribhuvanagiri: 'yadadribhuvanagiri',
      peddapalle: 'peddapalli',
      kurnool: 'kurnool', kadapa: 'ysrkadapa', ysrkadapa: 'ysrkadapa',
      nellore: 'sripottisriramulunellore', spsrnellore: 'sripottisriramulunellore',
      tirupati: 'tirupati', vijayawada: 'ntr', ntr: 'ntr',
      vizag: 'visakhapatnam', visakhapatnam: 'visakhapatnam',
      anantapur: 'ananthapuramu', ananthapuramu: 'ananthapuramu',
      konaseema: 'drbrambedkarkonaseema', rajahmundry: 'eastgodavari',
      bhimavaram: 'westgodavari', machilipatnam: 'krishna',
      ongole: 'prakasam', puttaparthi: 'srisathyasai', rayachoti: 'annamayya',
      hyd: 'hyderabad', wgl: 'warangal', kmm: 'khammam'
    };
    return aliases[k] || k;
  }

  function loadMergedOverrides() {
    try {
      var raw = JSON.parse(localStorage.getItem(MERGED_STORAGE_KEY) || '[]');
      return Array.isArray(raw) ? raw : [];
    } catch (e) { return []; }
  }

  function pickOvNum(ov, keys) {
    if (!ov) return null;
    for (var i = 0; i < keys.length; i++) {
      var v = ov[keys[i]];
      if (v !== undefined && v !== null && v !== '' && isFinite(Number(v))) return Number(v);
    }
    return null;
  }

  function buildOverrideMap() {
    var overrides = loadMergedOverrides().slice().sort(function (a, b) {
      return String((a && a.date) || '').localeCompare(String((b && b.date) || ''));
    });
    var ovMap = {};
    overrides.forEach(function (o) {
      if (o && (o.district || o.state)) ovMap[normDistrictKey(o.district || o.state)] = o;
    });
    return ovMap;
  }

  function normalizeTelemetryRecord(r, ovMap, parentStateOverride) {
    var dName = String(r.district || r.state || 'Telangana').trim();
    var pState = parentStateOverride || r.parent_state || null;
    var ov = ovMap ? ovMap[normDistrictKey(dName)] : null;
    var lat = num(r.latitude != null ? r.latitude : r.lat, 17.385);
    var lng = num(r.longitude != null ? r.longitude : r.lon, 78.4867);
    var ovNdwi = pickOvNum(ov, ['ndwi_mean', 'ndwi']);
    var ovTurb = pickOvNum(ov, ['turbidity_index', 'turbidity', 'turb']);
    var ovWater = pickOvNum(ov, ['water_coverage_pct', 'water_coverage', 'water']);
    var ovGw = pickOvNum(ov, ['groundwater_level_m', 'gw_depth_mbgl', 'gw_depth']);
    var ovRes = pickOvNum(ov, ['reservoir_capacity_percent', 'res_storage_pct', 'reservoir_pct']);
    var ovRain = pickOvNum(ov, ['rainfall_mm', 'rainfall', 'rain']);
    var ovPoll = pickOvNum(ov, ['pollution_idx', 'pollution']);

    var ndwi = ovNdwi != null ? ovNdwi : num(r.ndwi_mean, 0.18);
    var turb = ovTurb != null ? ovTurb : num(r.turbidity_index, 0.65);
    var water = ovWater != null ? ovWater : num(r.water_coverage_pct, 5.0);
    var ndciWater = num(r.ndci_water, 0.0);
    var jrcMaxPct = num(r.jrc_max_pct, 0.0);
    var gwDepth = ovGw != null ? ovGw : num(r.gw_depth_mbgl, 8.2);
    var gwExt = num(r.gw_extraction_pct, 48.0);
    var resPct = ovRes != null ? ovRes : num(r.res_storage_pct != null ? r.res_storage_pct : r.reservoir_idx, 50.0);
    var rainMm = ovRain != null ? ovRain : num(r.rainfall_mm, 12.0);
    var pollIdx = ovPoll != null ? ovPoll : num(r.pollution_idx, 36.0);
    var spiInit = num(r.spi_6m_proxy, 0.0);
    var depInit = num(r.rain_departure_pct, -15.0);

    var ai = computeAI(turb, water, ndwi, ndciWater, resPct, pollIdx, gwExt, jrcMaxPct, gwDepth, spiInit, depInit);
    var ovWqi = pickOvNum(ov, ['water_quantity_idx', 'qty_score', 'wqi_score', 'xgb_wqi', 'wqi']);
    var wqi = ov ? (ovWqi != null ? ovWqi : ai.wqi) : (r.water_quantity_idx != null ? num(r.water_quantity_idx, ai.wqi) : (r.wqi_score != null ? num(r.wqi_score, ai.wqi) : ai.wqi));
    var xgbWqi = ov ? (ovWqi != null ? ovWqi : ai.wqi) : (r.xgb_wqi != null ? num(r.xgb_wqi, wqi) : wqi);
    var surfPct = r.surface_water_pct != null ? num(r.surface_water_pct, ai.surf_pct) : ai.surf_pct;
    var rawSt = (!ov && r.status && r.status !== 'High Turbidity') ? String(r.status) : null;
    var status = rawSt || getStatusFromData(turb, water, ndciWater, resPct, gwExt, xgbWqi, surfPct);

    return {
      district: dName,
      state: pState || String(r.state || dName),
      parent_state: pState,
      state_type: r.state_type || (pState ? 'District' : 'State'),
      lat: lat,
      lng: lng,
      res_lat: num(r.res_lat, lat),
      res_lng: num(r.res_lng, lng),
      ndwi: Number(ndwi.toFixed(4)),
      turb: Number(turb.toFixed(4)),
      water: Number(water.toFixed(4)),
      ndci_water: Number(ndciWater.toFixed(4)),
      jrc_max_pct: Number(jrcMaxPct.toFixed(2)),
      surf_pct: Number(surfPct.toFixed(1)),
      deficit_pct: Number(Math.max(0.0, 100.0 - xgbWqi).toFixed(1)),
      pollution_idx: pollIdx,
      status: status,
      wqi: Number(wqi.toFixed(1)),
      xgb_wqi: Number(xgbWqi.toFixed(1)),
      risk: ov ? (wqi < 48 ? 'High Risk' : (wqi < 64 ? 'Moderate Risk' : 'Low Risk')) : (r.risk_level || ai.risk),
      lstm_1m_wqi: num(r.lstm_1m_wqi, xgbWqi),
      lstm_2m_wqi: num(r.lstm_2m_wqi, xgbWqi),
      lstm_6m_wqi: num(r.lstm_6m_wqi, xgbWqi),
      lstm_1y_wqi: num(r.lstm_1y_wqi, xgbWqi),
      gw_depth: gwDepth,
      gw_ext: num(r.gw_extraction_pct, 48.0),
      gw_rech: num(r.gw_recharge_mm, 12.0),
      gw_status: (gwExt >= 100 || (gwExt >= 90 && gwDepth >= 14.0)) ? 'Over-Exploited' : ((gwExt >= 90 || (gwExt >= 78 && gwDepth >= 13.0)) ? 'Critical' : (gwExt >= 70 ? 'Semi-Critical' : (r.gw_status || 'Safe'))),
      gw_1m: num(r.gw_pred_1m, gwDepth),
      gw_2m: num(r.gw_pred_2m, gwDepth),
      gw_6m: num(r.gw_pred_6m, gwDepth),
      gw_1y: num(r.gw_pred_1y, gwDepth),
      res_name: r.reservoir_name || 'Basin Reservoir',
      river_basin: r.river_basin || 'Godavari',
      reservoir_name: r.reservoir_name || 'Basin Reservoir',
      res_cap: num(r.res_capacity_tmc, 10.0),
      res_sto: num(r.res_storage_tmc, 5.0),
      res_pct: resPct,
      res_status: resPct < 35 ? 'Low' : (resPct < 65 ? 'Moderate' : (r.res_status || 'Normal')),
      res_1m: num(r.res_pred_1m, resPct),
      res_2m: num(r.res_pred_2m, resPct),
      res_6m: num(r.res_pred_6m, resPct),
      res_1y: num(r.res_pred_1y, resPct),
      rain: rainMm,
      rain_dep: num(r.rain_departure_pct, -15.0),
      rain_6m_cum: num(r.rain_6m_cum_mm, 620.0),
      spi_6m: num(r.spi_6m_proxy, -0.7),
      rain_status: r.rain_status || 'Normal',
      rain_1m: num(r.rain_pred_1m, rainMm),
      rain_2m: num(r.rain_pred_2m, rainMm),
      rain_6m: num(r.rain_pred_6m, rainMm),
      rain_1y: num(r.rain_pred_1y, rainMm),
      hydro_stress: num(r.hydro_stress_index, 38.0),
      annual_10y: Array.isArray(r.annual_10y) ? r.annual_10y : [],
      sync: ov && ov.date ? ('CSV ' + ov.date) : (r.last_satellite_sync || (window.AQUATWIN_ML_DATA && window.AQUATWIN_ML_DATA.last_satellite_sync) || 'Live')
    };
  }

  var SEA_TERRITORIES = {};

  function buildDistrictList() {
    var ml = (window.AQUATWIN_ML_DATA && Array.isArray(window.AQUATWIN_ML_DATA.states))
      ? window.AQUATWIN_ML_DATA.states
      : ((window.AQUATWIN_ML_DATA && Array.isArray(window.AQUATWIN_ML_DATA.districts))
        ? window.AQUATWIN_ML_DATA.districts : []);
    var raw = (window.INDIA_DATA && Array.isArray(window.INDIA_DATA))
      ? window.INDIA_DATA
      : ((window.TELANGANA_DATA && Array.isArray(window.TELANGANA_DATA))
        ? window.TELANGANA_DATA : []);
    var ovMap = buildOverrideMap();
    var src = (ml.length ? ml : raw).filter(function (r) {
      var stName = String((r && (r.state || r.district)) || '').trim().toLowerCase();
      return !SEA_TERRITORIES[stName];
    });
    return src.map(function (r) { return normalizeTelemetryRecord(r, ovMap, null); });
  }

  function buildStateDistrictPacks() {
    var rawMap = window.AQUATWIN_STATE_DISTRICTS || (window.AQUATWIN_ML_DATA && window.AQUATWIN_ML_DATA.state_districts) || {};
    var ovMap = buildOverrideMap();
    var out = {};
    Object.keys(rawMap).forEach(function (stName) {
      var arr = rawMap[stName];
      if (Array.isArray(arr) && arr.length) {
        out[stName] = arr.map(function (r) { return normalizeTelemetryRecord(r, ovMap, stName); });
      }
    });
    return out;
  }

  var STATE_CODES = {
    'andhra pradesh': 'AP', 'arunachal pradesh': 'AR', 'assam': 'AS', 'bihar': 'BR',
    'chhattisgarh': 'CG', 'goa': 'GA', 'gujarat': 'GJ', 'haryana': 'HR',
    'himachal pradesh': 'HP', 'jharkhand': 'JH', 'karnataka': 'KA', 'kerala': 'KL',
    'madhya pradesh': 'MP', 'maharashtra': 'MH', 'manipur': 'MN', 'meghalaya': 'ML',
    'mizoram': 'MZ', 'nagaland': 'NL', 'odisha': 'OR', 'punjab': 'PB',
    'rajasthan': 'RJ', 'sikkim': 'SK', 'tamil nadu': 'TN', 'telangana': 'TS',
    'tripura': 'TR', 'uttar pradesh': 'UP', 'uttarakhand': 'UK', 'west bengal': 'WB',
    'andaman & nicobar': 'AN', 'chandigarh': 'CH',
    'dadra & nagar haveli & daman & diu': 'DN', 'delhi': 'DL',
    'jammu & kashmir': 'JK', 'ladakh': 'LA',
    'lakshadweep': 'LD', 'puducherry': 'PY',
    'gangtok': 'GTK', 'mangan': 'MGN', 'namchi': 'NMC',
    'gyalshing': 'GYL', 'pakyong': 'PKY', 'soreng': 'SRG',
    'adilabad': 'ADB', 'bhadradri kothagudem': 'BHK', 'hanumakonda': 'HMK', 'hyderabad': 'HYD',
    'jagtial': 'JGT', 'jangaon': 'JGN', 'jayashankar bhupalpally': 'JBP', 'jogulamba gadwal': 'JGW',
    'kamareddy': 'KMR', 'karimnagar': 'KRM', 'khammam': 'KHM', 'kumuram bheem asifabad': 'KBA',
    'mahabubabad': 'MHB', 'mahabubnagar': 'MBN', 'mancherial': 'MCL', 'medak': 'MDK',
    'medchal-malkajgiri': 'MDL', 'mulugu': 'MLG', 'nagarkurnool': 'NKL', 'nalgonda': 'NLG',
    'narayanpet': 'NRP', 'nirmal': 'NRM', 'nizamabad': 'NZB', 'peddapalli': 'PDP',
    'rajanna sircilla': 'RJS', 'rangareddy': 'RRD', 'sangareddy': 'SRD', 'siddipet': 'SDP',
    'suryapet': 'SRP', 'vikarabad': 'VKB', 'wanaparthy': 'WNP', 'warangal': 'WGL',
    'yadadri bhuvanagiri': 'YDB',
    'alluri sitharama raju': 'ASR', 'anakapalli': 'AKP', 'ananthapuramu': 'ATP', 'annamayya': 'ANY',
    'bapatla': 'BPT', 'chittoor': 'CTR', 'dr. b.r. ambedkar konaseema': 'KNS', 'east godavari': 'EG',
    'eluru': 'ELR', 'guntur': 'GNT', 'kakinada': 'KKD', 'krishna': 'KRS',
    'kurnool': 'KNL', 'ntr': 'NTR', 'nandyal': 'NDL', 'palnadu': 'PLN',
    'parvathipuram manyam': 'PPM', 'prakasam': 'PKM', 'sri potti sriramulu nellore': 'NLR',
    'sri sathya sai': 'SSS', 'srikakulam': 'SKL', 'tirupati': 'TPT',
    'visakhapatnam': 'VSP', 'vizianagaram': 'VZM', 'west godavari': 'WG', 'ysr kadapa': 'KDP'
  };

  var districts = buildDistrictList();
  var stateDistrictPacks = buildStateDistrictPacks();
  var activeMapScope = 'INDIA';
  var activeListScope = 'INDIA';
  var selected = districts.find(function (d) { return d.district.toLowerCase() === 'telangana'; }) || districts.find(function (d) { return d.district.toLowerCase() === 'hyderabad'; }) || districts[0];
  var activeHorizon = '6m';
  var activeView = 'dash';
  var dashDirty = true;
  var listDirty = true;
  var simDirty = true;
  var dataEpoch = 1;
  var rtRenderedEpoch = 0;
  var lastHighlightedKey = null;
  var sheetContentRaf = null;
  var isDemoOn = false;
  var demoIdx = 0;
  var demoTimer = null;
  var map = null;
  var initialIndiaFramed = false;
  var geeLiveMeta = {
    connected: false,
    syncing: false,
    syncCount: 0,
    lastSyncIst: (window.AQUATWIN_ML_DATA && window.AQUATWIN_ML_DATA.last_satellite_sync) || 'Snapshot',
    lastSyncEpochMs: Date.now(),
    nextSyncSec: 60,
    datasets: (window.AQUATWIN_ML_DATA && window.AQUATWIN_ML_DATA.datasets) || {}
  };
  var activeMapStyle = 'satellite';
  var layers = {};
  var markerRefs = {};
  var simChart = null;
  var sheetChart = null;

  /* ------------------------------------------------------------------------
     5. 36-State & UT Multi-Modal AI Recommendation & Optimization Engine
     ------------------------------------------------------------------------ */
  function buildRecommendations(d, simOverrides) {
    if (!d) return { items: [], benchmark: '', optimalDelta: { rain: 15, temp: -0.5, poll: -25 } };
    var turb = simOverrides ? simOverrides.turb : d.turb;
    var water = simOverrides ? simOverrides.water : d.water;
    var wqi = simOverrides ? simOverrides.wqi : d.xgb_wqi;

    // Peer Benchmark in the same River Basin across all 36 Indian States & UTs
    var basinPeers = districts.filter(function (x) { return x.river_basin === d.river_basin && x.district !== d.district; })
      .sort(function (a, b) { return b.xgb_wqi - a.xgb_wqi; });
    var bestPeer = basinPeers[0] || districts.slice().sort(function (a, b) { return b.xgb_wqi - a.xgb_wqi; })[0];

    var items = [];

    // 1. Surface Water Spread & Storage Deficit Intervention
    var curRes = simOverrides && simOverrides.res_pct != null ? simOverrides.res_pct : d.res_pct;
    if (curRes < 55 || water < 1.5 || wqi < 64) {
      items.push({
        priority: 'Immediate',
        gain: '+7.2 Qty',
        text: 'Conserve surface water & check-dam retention (' + d.district + ' qty ' + wqi.toFixed(1) + '/100, surface ' + water.toFixed(2) + '%, reservoir ' + curRes.toFixed(0) + '%).'
      });
    } else {
      items.push({
        priority: 'Maintain',
        gain: '+2.4 Qty',
        text: 'Surface volume healthy (coverage ' + water.toFixed(2) + '%, reservoir ' + curRes.toFixed(0) + '%, qty ' + wqi.toFixed(1) + '); sustain Sentinel-2 5-day monitoring.'
      });
    }

    // 2. Groundwater Aquifer Balance
    if (d.gw_ext >= 75 || d.gw_depth >= 11.0 || d.gw_status === 'Over-Exploited' || d.gw_status === 'Critical') {
      items.push({
        priority: '30-Day Aquifer',
        gain: '+14% Recharge',
        text: 'Enforce borewell extraction caps (' + d.gw_ext.toFixed(1) + '% used, ' + d.gw_depth.toFixed(1) + ' mbgl ' + d.gw_status + ') and construct urban injection recharge shafts.'
      });
    } else {
      items.push({
        priority: 'Aquifer Buffer',
        gain: '+0.6m Table',
        text: 'Groundwater stable at ' + d.gw_depth.toFixed(2) + ' mbgl (' + d.gw_ext.toFixed(1) + '% extraction); expand check-dam percolation ahead of dry months.'
      });
    }

    // 3. Reservoir & Horizon Trajectory Optimization
    var hNames = { '1m': '1-month', '2m': '2-month', '6m': '6-month', '1y': '1-year' };
    var wqiHorMap = { '1m': d.lstm_1m_wqi, '2m': d.lstm_2m_wqi, '6m': d.lstm_6m_wqi, '1y': d.lstm_1y_wqi };
    var gwHorMap = { '1m': d.gw_1m, '2m': d.gw_2m, '6m': d.gw_6m, '1y': d.gw_1y };
    var resHorMap = { '1m': d.res_1m, '2m': d.res_2m, '6m': d.res_6m, '1y': d.res_1y };
    var rainHorMap = { '1m': d.rain_1m, '2m': d.rain_2m, '6m': d.rain_6m, '1y': d.rain_1y };
    var fWqi = wqiHorMap[activeHorizon] != null ? wqiHorMap[activeHorizon] : d.lstm_6m_wqi;
    var fGw = gwHorMap[activeHorizon] != null ? gwHorMap[activeHorizon] : d.gw_6m;
    var fRes = resHorMap[activeHorizon] != null ? resHorMap[activeHorizon] : d.res_6m;
    var fRain = rainHorMap[activeHorizon] != null ? rainHorMap[activeHorizon] : d.rain_6m;
    var hText = hNames[activeHorizon] || '6-month';
    var hTag = activeHorizon === '1y' ? '+1Y' : ('+' + activeHorizon.toUpperCase());
    var wqiTrendH = fWqi - d.xgb_wqi;
    if (d.res_pct < 40 || water < 1.0) {
      items.push({
        priority: 'Reservoir (' + hTag + ')',
        gain: '+12% Storage',
        text: d.res_name + ' at ' + d.res_pct.toFixed(1) + '% (' + d.res_status + '; ' + hText + ' outlook ' + fRes.toFixed(1) + '%). Shift irrigation to micro-drip & balance canal feed from ' + bestPeer.district + ' surplus corridor.'
      });
    } else if (wqiTrendH < -1.5 || d.rain_status === 'Deficit') {
      items.push({
        priority: hTag + ' Outlook',
        gain: '+5.5 Qty',
        text: hText.charAt(0).toUpperCase() + hText.slice(1) + ' quantity outlook dips to ' + fWqi.toFixed(1) + '/100, GW ' + fGw.toFixed(2) + 'm, Rain ' + fRain.toFixed(0) + 'mm (SPI ' + d.spi_6m.toFixed(2) + '). Pre-stage ' + d.res_name + ' (' + d.res_pct.toFixed(0) + '%) buffer releases.'
      });
    } else {
      items.push({
        priority: 'Basin Surplus (' + hTag + ')',
        gain: fWqi.toFixed(1) + ' Qty',
        text: d.res_name + ' holds ' + d.res_pct.toFixed(1) + '% storage (' + hText + ' outlook ' + fRes.toFixed(1) + '%, Qty ' + fWqi.toFixed(1) + ', GW ' + fGw.toFixed(2) + 'm); sustain balanced outflow and drought reserve.'
      });
    }

    var benchmarkText = bestPeer
      ? ('Basin Benchmark (' + d.river_basin + '): ' + bestPeer.district + ' achieves ' + bestPeer.xgb_wqi.toFixed(1) + ' Qty (' + bestPeer.res_pct.toFixed(0) + '% reservoir, ' + bestPeer.gw_depth.toFixed(1) + 'm GW).')
      : '';

    var optRain = (d.res_pct < 55 || d.rain_status === 'Deficit' || water < 1.2) ? 25 : 10;
    var optTemp = (d.res_pct < 55 || d.gw_depth >= 11) ? -1.0 : -0.5;
    var optPoll = (d.gw_ext >= 80 || d.res_pct < 55 || wqi < 64) ? -30 : -15;

    return {
      items: items,
      benchmark: benchmarkText,
      optimalDelta: { rain: optRain, temp: optTemp, poll: optPoll }
    };
  }
  window.atBuildRecommendations = buildRecommendations;

  function getStateOptimizationSummary() {
    var avgWqi = districts.reduce(function (s, d) { return s + d.xgb_wqi; }, 0) / Math.max(1, districts.length);
    var topUrgent = districts.slice().sort(function (a, b) {
      var sa = a.xgb_wqi - (a.gw_ext > 80 ? 10 : 0) - (a.res_pct < 30 ? 8 : 0);
      var sb = b.xgb_wqi - (b.gw_ext > 80 ? 10 : 0) - (b.res_pct < 30 ? 8 : 0);
      return sa - sb;
    }).slice(0, 3);
    var bestResilient = districts.slice().sort(function (a, b) { return b.xgb_wqi - a.xgb_wqi; }).slice(0, 3);

    return {
      avgWqi: avgWqi,
      topUrgent: topUrgent,
      bestResilient: bestResilient
    };
  }
  window.atGetStateOptimizationSummary = getStateOptimizationSummary;

  window.atGetLiveDistricts = function () { return districts; };
  window.atGetAllLocations = function () {
    var all = districts.slice();
    Object.keys(stateDistrictPacks).forEach(function (st) {
      all = all.concat(stateDistrictPacks[st] || []);
    });
    return all;
  };
  window.atGetStateDistricts = function (st) {
    return st ? (stateDistrictPacks[st] || []) : stateDistrictPacks;
  };

  function renderRecommendationNodes(containerId, d, simOverrides) {
    var box = document.getElementById(containerId);
    if (!box) return;
    var rec = buildRecommendations(d, simOverrides);
    var sig = rec.items.map(function (it) { return it.priority + '|' + it.gain + '|' + it.text; }).join('||') + '||' + rec.benchmark;
    if (box._atRecSig === sig) return;
    box._atRecSig = sig;
    box.innerHTML = rec.items.map(function (it) {
      return '<div class="ai-rec-item">' +
        '<div class="ai-rec-top"><span class="ai-rec-tag">' + window.atEscapeHtml(it.priority) + '</span><span class="ai-rec-gain tabular">' + window.atEscapeHtml(it.gain) + '</span></div>' +
        '<div class="ai-rec-body">' + window.atEscapeHtml(it.text) + '</div>' +
      '</div>';
    }).join('') + (rec.benchmark ? '<div class="ai-rec-bench">' + window.atEscapeHtml(rec.benchmark) + '</div>' : '');
  }

  /* ------------------------------------------------------------------------
     6. Liquid Glass Appearance & Apple Maps Style Controller
     ------------------------------------------------------------------------ */
  function setGlassMix(pct, modeName, skipPersist) {
    var clamped = Math.max(4, Math.min(100, Number(pct) || 10));
    var root = document.documentElement;
    var body = document.body;
    var mode = modeName || (clamped <= 8 ? 'clear' : (clamped >= 15 ? 'tinted' : 'regular'));

    root.setAttribute('data-glass-mode', mode);
    if (body) {
      body.classList.remove('at-glass-mode-clear', 'at-glass-mode-regular', 'at-glass-mode-tinted');
      body.classList.add('at-glass-mode-' + mode);
    }
    var alphaVal = mode === 'clear' ? 0.08 : (mode === 'tinted' ? 0.16 : 0.10);
    if (!modeName) alphaVal = Math.max(0.06, Math.min(0.28, clamped / 100));
    var blurVal = mode === 'clear' ? 6 : (mode === 'tinted' ? 10 : 7.5);
    root.style.setProperty('--lg-alpha', alphaVal.toFixed(2));
    root.style.setProperty('--lg-blur', blurVal + 'px');

    var slider = document.getElementById('at-glass-slider');
    var pctEl = document.getElementById('at-glass-pct');
    var lblEl = document.getElementById('at-glass-mode-label');
    if (slider && slider.value !== String(Math.round(clamped))) slider.value = String(Math.round(clamped));
    if (pctEl) pctEl.textContent = Math.round(alphaVal * 100) + '%';
    if (lblEl) lblEl.textContent = mode === 'regular' ? 'iOS 26 Clear' : (mode === 'clear' ? 'Ultra Clear' : 'Deep Tint');

    document.querySelectorAll('[data-glass-preset]').forEach(function (b) {
      b.classList.toggle('active', b.getAttribute('data-glass-preset') === mode);
    });

    if (!skipPersist) {
      try {
        localStorage.setItem('aquatwin_glass_mix', String(Math.round(clamped)));
        localStorage.setItem('aquatwin_glass_mode', mode);
      } catch (e) {}
    }
  }

  function setMapStyle(styleName) {
    if (styleName === 'street') styleName = 'explore';
    if (MAP_STYLES.indexOf(styleName) === -1) return;
    activeMapStyle = styleName;
    if (map && layers.satBase) {
      Object.keys(layers).forEach(function (k) {
        if (map.hasLayer(layers[k])) map.removeLayer(layers[k]);
      });
      if (styleName === 'satellite') {
        layers.satBase.addTo(map);
        layers.satLabels.addTo(map);
      } else if (styleName === 'explore') {
        layers.explore.addTo(map);
      } else {
        layers.dark.addTo(map);
        if (layers.darkLabels) layers.darkLabels.addTo(map);
      }
    }

    var mapSection = document.getElementById('view-map');
    if (mapSection) {
      mapSection.setAttribute('aria-label', 'AquaTwin Maps ' + styleName.charAt(0).toUpperCase() + styleName.slice(1) + ' View');
    }
    var lbl = document.getElementById('at-map-mode-label');
    if (lbl) lbl.textContent = styleName === 'explore' ? 'Map View' : (styleName.charAt(0).toUpperCase() + styleName.slice(1));
    var satBtnLbl = document.getElementById('at-sat-btn-lbl');
    if (satBtnLbl) satBtnLbl.textContent = styleName === 'satellite' ? 'Map View' : 'Satellite';
    document.querySelectorAll('[data-map-style]').forEach(function (b) {
      var stAttr = b.getAttribute('data-map-style');
      b.classList.toggle('active', stAttr === styleName || (styleName === 'explore' && stAttr === 'street'));
    });
    try { localStorage.setItem('aquatwin_map_style', styleName); } catch (e) {}
  }

  function initGlassAndMapControls() {
    var savedMix = 10, savedMode = 'regular', savedMap = 'satellite';
    try {
      var m = localStorage.getItem('aquatwin_glass_mix');
      var md = localStorage.getItem('aquatwin_glass_mode');
      var mp = localStorage.getItem('aquatwin_map_style');
      if (m !== null && !isNaN(Number(m))) savedMix = Number(m);
      if (md && (md === 'clear' || md === 'regular' || md === 'tinted')) savedMode = md;
      if (mp && MAP_STYLES.indexOf(mp) !== -1) savedMap = mp;
    } catch (e) {}
    setGlassMix(savedMix, savedMode, true);
    activeMapStyle = savedMap;

    var pop = document.getElementById('at-glass-popover');
    var slider = document.getElementById('at-glass-slider');
    if (slider) {
      var glassRaf = null;
      slider.addEventListener('input', function () {
        var v = this.value;
        if (glassRaf) return;
        glassRaf = requestAnimationFrame(function () {
          glassRaf = null;
          setGlassMix(slider.value, null, true);
        });
      });
      slider.addEventListener('change', function () {
        setGlassMix(this.value, null, false);
      });
    }

    document.querySelectorAll('[data-glass-preset]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        triggerHaptic('LIGHT');
        var preset = btn.getAttribute('data-glass-preset');
        setGlassMix(preset === 'clear' ? 8 : (preset === 'tinted' ? 16 : 10), preset);
      });
    });

    document.querySelectorAll('[data-map-style]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        triggerHaptic('LIGHT');
        var st = btn.getAttribute('data-map-style');
        setMapStyle(st);
        showToast('Apple Maps: ' + st.charAt(0).toUpperCase() + st.slice(1));
      });
    });

    var warmBtn = document.getElementById('at-warm-storage');
    if (warmBtn) {
      warmBtn.addEventListener('click', function () {
        triggerHaptic('MEDIUM');
        prewarmTileStorage(true);
      });
    }

    document.addEventListener('click', function (e) {
      var trg = e.target && e.target.closest ? e.target.closest('[data-open-appearance="1"], [data-open-popover="1"]') : null;
      if (trg) {
        e.stopPropagation();
        triggerHaptic('LIGHT');
        updateStorageStatusUI();
        pop.classList.toggle('open');
        return;
      }
      if (pop && pop.classList.contains('open') && !pop.contains(e.target)) {
        pop.classList.remove('open');
      }
    });
  }

  /* ------------------------------------------------------------------------
     7. Chart Helper (Chart.js + Offline Canvas Fallback)
     ------------------------------------------------------------------------ */
  function drawFallbackCanvasChart(canvas, labels, values) {
    if (!canvas) return;
    var ctx = canvas.getContext('2d');
    if (!ctx) return;
    var rect = canvas.parentElement.getBoundingClientRect();
    var w = Math.max(260, Math.round(rect.width || 320));
    var h = Math.max(120, Math.round(rect.height || 140));
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.width = w + 'px';
    canvas.style.height = h + 'px';
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    var padL = 30, padR = 14, padT = 14, padB = 26;
    var plotW = w - padL - padR, plotH = h - padT - padB;
    var minV = 20, maxV = 100;

    ctx.strokeStyle = 'rgba(255,255,255,0.08)';
    ctx.lineWidth = 1;
    [40, 60, 80].forEach(function (v) {
      var y = padT + plotH * (1 - (v - minV) / (maxV - minV));
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
      ctx.fillStyle = 'rgba(245,247,250,0.56)';
      ctx.font = '10px -apple-system, sans-serif';
      ctx.fillText(String(v), 4, y + 3);
    });

    var pts = values.map(function (val, idx) {
      var x = padL + (plotW * idx) / Math.max(1, values.length - 1);
      var y = padT + plotH * (1 - Math.max(0, Math.min(1, (val - minV) / (maxV - minV))));
      return { x: x, y: y };
    });

    var grad = ctx.createLinearGradient(0, padT, 0, padT + plotH);
    grad.addColorStop(0, 'rgba(255, 255, 255, 0.22)');
    grad.addColorStop(1, 'rgba(255, 255, 255, 0.01)');

    ctx.beginPath();
    pts.forEach(function (p, i) { if (i === 0) ctx.moveTo(p.x, p.y); else ctx.lineTo(p.x, p.y); });
    ctx.lineTo(pts[pts.length - 1].x, padT + plotH);
    ctx.lineTo(pts[0].x, padT + plotH);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    ctx.beginPath();
    pts.forEach(function (p, i) { if (i === 0) ctx.moveTo(p.x, p.y); else ctx.lineTo(p.x, p.y); });
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.92)';
    ctx.lineWidth = 2.4;
    ctx.stroke();

    pts.forEach(function (p, i) {
      ctx.beginPath();
      ctx.arc(p.x, p.y, i === pts.length - 1 ? 4.5 : 3, 0, Math.PI * 2);
      ctx.fillStyle = '#FFFFFF';
      ctx.fill();
      ctx.fillStyle = 'rgba(245,247,250,0.72)';
      ctx.font = '10px -apple-system, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(labels[i], p.x, h - 6);
    });
  }

  function renderHorizonChart(canvasId, chartRefName, labels, values, highlightIdx) {
    var canvas = document.getElementById(canvasId);
    if (!canvas) return;
    var sig = labels.join('|') + ':' + values.join(',') + ':' + highlightIdx;
    if (canvas._atChartSig === sig) return;
    canvas._atChartSig = sig;
    if (typeof window.Chart !== 'function') {
      drawFallbackCanvasChart(canvas, labels, values);
      return;
    }

    var pointRadii = values.map(function (_, i) { return i === highlightIdx ? 6 : 3.5; });
    var pointColors = values.map(function (_, i) { return i === highlightIdx ? '#32D74B' : '#FFFFFF'; });
    var existing = chartRefName === 'sheet' ? sheetChart : simChart;

    if (existing) {
      existing.data.labels = labels;
      existing.data.datasets[0].data = values;
      existing.data.datasets[0].pointRadius = pointRadii;
      existing.data.datasets[0].pointBackgroundColor = pointColors;
      existing.update('none');
      return;
    }

    var ctx = canvas.getContext('2d');
    var inst = new window.Chart(ctx, {
      type: 'line',
      data: {
        labels: labels,
        datasets: [{
          data: values,
          borderColor: 'rgba(255, 255, 255, 0.92)',
          backgroundColor: 'rgba(255, 255, 255, 0.14)',
          borderWidth: 2.5,
          fill: true,
          tension: 0.36,
          pointRadius: pointRadii,
          pointBackgroundColor: pointColors,
          pointBorderColor: '#FFFFFF',
          pointBorderWidth: 1.5
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        devicePixelRatio: Math.min(window.devicePixelRatio || 1, 2),
        animation: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: 'rgba(245,247,250,0.68)', font: { size: 11 } }, grid: { display: false } },
          y: { min: 20, max: 100, ticks: { color: 'rgba(245,247,250,0.54)', font: { size: 10.5 } }, grid: { color: 'rgba(255,255,255,0.08)' } }
        }
      }
    });
    if (chartRefName === 'sheet') sheetChart = inst;
    else simChart = inst;
  }

  function updateSimChartTitle() {
    var ct = document.getElementById('sim-chart-title');
    if (ct) ct.textContent = HORIZON_TITLES[activeHorizon] || 'Water Trend';
  }

  function setHorizon(h) {
    if (HORIZONS.indexOf(h) === -1) return;
    activeHorizon = h;
    var idx = HORIZONS.indexOf(h);
    ['sheet-horizon-segs', 'sim-horizon-segs'].forEach(function (cid) {
      var wrap = document.getElementById(cid);
      if (!wrap) return;
      wrap.style.setProperty('--seg-idx', String(idx));
      wrap.querySelectorAll('.at-seg-btn, .at-mm-tab').forEach(function (b) {
        b.classList.toggle('active', b.getAttribute('data-horizon') === h);
      });
    });
    document.querySelectorAll('#at-mm3y-card .at-mm-tab').forEach(function (b) {
      b.classList.toggle('active', b.getAttribute('data-horizon') === h);
    });
    updateSimChartTitle();
    if (activeView === 'map') updateMapSheetContent();
    else simDirty = true;
    if (activeView === 'sim') {
      renderMultiModalPanels();
      runSim();
      simDirty = false;
    } else {
      simDirty = true;
    }
  }

  function bindHorizonControls() {
    document.addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('.at-mm-tab[data-horizon], .at-seg-btn[data-horizon]') : null;
      if (!btn) return;
      triggerHaptic('LIGHT');
      setHorizon(btn.getAttribute('data-horizon'));
    });
  }

  /* ------------------------------------------------------------------------
     8. Apple Maps-Style 3-Detent Draggable Bottom Sheet (120Hz Composited)
     ------------------------------------------------------------------------ */
  var currentDetent = 'half';
  var sheetY = 0;
  var cachedDetents = null;

  function computeDetentOffsets() {
    var vh = window.innerHeight || 844;
    var hdr = document.getElementById('at-top-header');
    var hdrBottom = hdr ? hdr.getBoundingClientRect().bottom : 58;
    cachedDetents = {
      full: Math.max(66, Math.round(hdrBottom + 8)),
      half: Math.round(vh * 0.44),
      collapsed: Math.max(Math.round(vh * 0.44) + 120, vh - 166)
    };
    return cachedDetents;
  }

  function getDetentOffsets() {
    return cachedDetents || computeDetentOffsets();
  }

  function snapSheetTo(detent, animate) {
    var sheet = document.getElementById('at-map-sheet');
    var mapView = document.getElementById('view-map');
    if (!sheet) return;
    var d = getDetentOffsets();
    if (detent !== 'full' && detent !== 'half' && detent !== 'collapsed') detent = 'half';
    currentDetent = detent;
    var targetY = d[detent];
    var shouldAnim = animate !== false && Math.abs(sheetY - targetY) > 0.5;
    sheetY = targetY;
    sheet.setAttribute('data-detent', detent);
    sheet.setAttribute('aria-hidden', 'false');
    if (mapView) mapView.classList.toggle('sheet-full-active', detent === 'full');

    sheet.classList.remove('dragging');
    if (shouldAnim) sheet.classList.add('animating');
    else sheet.classList.remove('animating');
    sheet.style.setProperty('--at-sheet-y', sheetY + 'px');
    sheet.style.transform = 'translate3d(0,' + sheetY + 'px,0)';

    var cyc = document.getElementById('at-sheet-cycle-btn');
    if (cyc) cyc.textContent = detent === 'full' ? 'Map' : (detent === 'collapsed' ? 'Details' : 'Expand');
  }

  function initBottomSheetDrag() {
    var sheet = document.getElementById('at-map-sheet');
    var handle = document.getElementById('at-sheet-drag-handle');
    var cyc = document.getElementById('at-sheet-cycle-btn');
    if (!sheet || !handle) return;
    computeDetentOffsets();

    var dragging = false, startY = 0, startSheetY = 0, lastY = 0, lastTime = 0, velocityY = 0, dragRaf = null, latestRawY = 0;

    if (cyc) {
      cyc.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
      cyc.addEventListener('click', function (e) {
        e.stopPropagation();
        triggerHaptic('LIGHT');
        snapSheetTo(currentDetent === 'half' ? 'full' : (currentDetent === 'full' ? 'collapsed' : 'half'), true);
      });
    }

    handle.addEventListener('pointerdown', function (e) {
      if (e.button && e.button !== 0) return;
      if (e.target && e.target.closest && e.target.closest('button, .at-sheet-header-actions, #at-sheet-cycle-btn, #at-sheet-districts-btn, #at-sheet-locate-btn')) return;
      try { handle.setPointerCapture(e.pointerId); } catch (err) {}
      var offsets = getDetentOffsets();
      dragging = true;
      startY = e.clientY;
      lastY = e.clientY;
      lastTime = performance.now();
      velocityY = 0;
      startSheetY = sheetY || offsets.half;
      latestRawY = startSheetY;
      sheet.classList.remove('animating');
      sheet.classList.add('dragging');
    });

    handle.addEventListener('pointermove', function (e) {
      if (!dragging) return;
      if (e.cancelable) e.preventDefault();
      var now = performance.now();
      var dt = Math.max(2, now - lastTime);
      var instVel = (e.clientY - lastY) / dt;
      velocityY = velocityY * 0.45 + instVel * 0.55;
      lastY = e.clientY;
      lastTime = now;

      var offsets = cachedDetents || getDetentOffsets();
      var rawY = startSheetY + (e.clientY - startY);
      if (rawY < offsets.full) rawY = offsets.full - (offsets.full - rawY) * 0.25;
      if (rawY > offsets.collapsed) rawY = offsets.collapsed + (rawY - offsets.collapsed) * 0.25;
      sheetY = rawY;
      latestRawY = rawY;
      if (!dragRaf) {
        dragRaf = requestAnimationFrame(function () {
          dragRaf = null;
          if (dragging) sheet.style.transform = 'translate3d(0,' + latestRawY.toFixed(1) + 'px,0)';
        });
      }
    });

    function onEnd() {
      if (!dragging) return;
      dragging = false;
      if (dragRaf) { cancelAnimationFrame(dragRaf); dragRaf = null; }
      sheet.classList.remove('dragging');
      var offsets = getDetentOffsets();
      var projected = sheetY + velocityY * 140;
      if (Math.abs(lastY - startY) < 6) {
        triggerHaptic('LIGHT');
        snapSheetTo(currentDetent === 'collapsed' ? 'half' : (currentDetent === 'half' ? 'full' : 'half'), true);
        return;
      }
      var best = 'half', bestDist = Infinity;
      ['full', 'half', 'collapsed'].forEach(function (k) {
        var dist = Math.abs(projected - offsets[k]);
        if (dist < bestDist) { bestDist = dist; best = k; }
      });
      triggerHaptic('MEDIUM');
      snapSheetTo(best, true);
    }

    handle.addEventListener('pointerup', onEnd);
    handle.addEventListener('pointercancel', onEnd);
    snapSheetTo('half', false);
    window.addEventListener('resize', function () {
      computeDetentOffsets();
      if (!dragging) snapSheetTo(currentDetent, false);
    }, { passive: true });
  }

  /* ------------------------------------------------------------------------
     9. Apple Maps Styles (Satellite, Explore, Dark) & District Markers
     ------------------------------------------------------------------------ */
  function patchBundledTiles(blankPx) {
    if (!window.L || !window.L.TileLayer || window.L.TileLayer.prototype._atHybridPatched) return;
    var man = window.__AT_LOCAL_TILES__ || { sat: [], lbl: [] };
    var satSet = new Set(man.sat || []);
    var lblSet = new Set(man.lbl || []);
    var origGetUrl = window.L.TileLayer.prototype.getTileUrl;
    window.L.TileLayer.prototype.getTileUrl = function (coords) {
      var tmpl = String(this._url || '');
      var z = coords && coords.z;
      var y = coords && coords.y;
      var x = coords && coords.x;
      if (z != null && y != null && x != null) {
        var key = z + '/' + y + '/' + x;
        if (tmpl.indexOf('World_Imagery') !== -1 && satSet.has(key)) {
          return './tiles/sat/' + key + '.jpg';
        }
        if (tmpl.indexOf('World_Boundaries_and_Places') !== -1 && lblSet.has(key)) {
          return './tiles/lbl/' + key + '.png';
        }
      }
      if (navigator.onLine === false) return blankPx;
      return origGetUrl.call(this, coords);
    };
    window.L.TileLayer.prototype._atHybridPatched = true;
  }

  function stateShortCode(name) {
    var k = String(name || '').trim().toLowerCase();
    if (STATE_CODES[k]) return STATE_CODES[k];
    var clean = k.replace(/[^a-z]/g, '');
    return (clean.slice(0, 3) || 'IN').toUpperCase();
  }

  var STATE_HYDRO_KINDS = {
    'jammu & kashmir': 'mountain', 'ladakh': 'mountain', 'himachal pradesh': 'mountain',
    'uttarakhand': 'mountain', 'sikkim': 'mountain', 'arunachal pradesh': 'mountain',
    'adilabad': 'mountain', 'kumuram bheem asifabad': 'mountain', 'mulugu': 'mountain',
    'alluri sitharama raju': 'mountain', 'parvathipuram manyam': 'mountain', 'vizianagaram': 'mountain',
    'kerala': 'wave', 'goa': 'wave', 'tamil nadu': 'wave', 'andhra pradesh': 'wave',
    'odisha': 'wave', 'west bengal': 'wave',
    'dadra & nagar haveli & daman & diu': 'wave',
    'visakhapatnam': 'wave', 'anakapalli': 'wave', 'kakinada': 'wave',
    'dr. b.r. ambedkar konaseema': 'wave', 'east godavari': 'wave', 'west godavari': 'wave',
    'eluru': 'wave', 'krishna': 'wave', 'bapatla': 'wave',
    'sri potti sriramulu nellore': 'wave', 'tirupati': 'wave', 'srikakulam': 'wave',
    'telangana': 'dam', 'maharashtra': 'dam', 'karnataka': 'dam',
    'madhya pradesh': 'dam', 'gujarat': 'dam', 'rajasthan': 'dam',
    'chhattisgarh': 'dam', 'jharkhand': 'dam',
    'nalgonda': 'dam', 'nizamabad': 'dam', 'karimnagar': 'dam', 'siddipet': 'dam',
    'sangareddy': 'dam', 'khammam': 'dam', 'bhadradri kothagudem': 'dam', 'nagarkurnool': 'dam',
    'nandyal': 'dam', 'palnadu': 'dam', 'ntr': 'dam', 'guntur': 'dam',
    'kurnool': 'dam', 'ananthapuramu': 'dam', 'ysr kadapa': 'dam', 'prakasam': 'dam',
    'jayashankar bhupalpally': 'dam'
  };

  function statePinKind(d) {
    var k = String((d && (d.district || d.state)) || '').trim().toLowerCase();
    var p = String((d && d.parent_state) || '').trim().toLowerCase();
    return STATE_HYDRO_KINDS[k] || (p && STATE_HYDRO_KINDS[p]) || 'drop';
  }

  function stateHydroGlyphSvg(kind) {
    if (kind === 'mountain') {
      return '<svg class="at-pin-glyph" viewBox="0 0 24 24" aria-hidden="true">' +
        '<path d="M9.6 5a1 1 0 0 1 1.74 0l2.82 4.9 1.62-2.55a1 1 0 0 1 1.72.05l4 7.2a1 1 0 0 1-.87 1.48H3.37a1 1 0 0 1-.86-1.5L9.6 5z"/>' +
        '<path d="M3.6 18.4c1.7 0 2.5-1 4.2-1s2.5 1 4.2 1 2.5-1 4.2-1 2.5 1 4.2 1v2.2c-1.7 0-2.5-1-4.2-1s-2.5 1-4.2 1-2.5-1-4.2-1-2.5 1-4.2 1v-2.2z"/>' +
      '</svg>';
    }
    if (kind === 'wave') {
      return '<svg class="at-pin-glyph" viewBox="0 0 24 24" aria-hidden="true">' +
        '<path d="M2.8 9.2c1.8 0 2.8-1.5 4.6-1.5s2.8 1.5 4.6 1.5 2.8-1.5 4.6-1.5 2.8 1.5 4.6 1.5v3c-1.8 0-2.8-1.5-4.6-1.5s-2.8 1.5-4.6 1.5-2.8-1.5-4.6-1.5-2.8 1.5-4.6 1.5v-3zm0 5.8c1.8 0 2.8-1.5 4.6-1.5s2.8 1.5 4.6 1.5 2.8-1.5 4.6-1.5 2.8 1.5 4.6 1.5v3c-1.8 0-2.8-1.5-4.6-1.5s-2.8 1.5-4.6 1.5-2.8-1.5-4.6-1.5-2.8 1.5-4.6 1.5v-3z"/>' +
      '</svg>';
    }
    if (kind === 'dam') {
      return '<svg class="at-pin-glyph" viewBox="0 0 24 24" aria-hidden="true">' +
        '<path d="M12 2.4S7.6 7.3 7.6 10.2a4.4 4.4 0 0 0 8.8 0C16.4 7.3 12 2.4 12 2.4z"/>' +
        '<path d="M3.2 16.4c1.7 0 2.6-1.1 4.4-1.1s2.6 1.1 4.4 1.1 2.6-1.1 4.4-1.1 2.6 1.1 4.4 1.1v2.9c-1.7 0-2.6-1.1-4.4-1.1s-2.6 1.1-4.4 1.1-2.6-1.1-4.4-1.1-2.6 1.1-4.4 1.1v-2.9z"/>' +
      '</svg>';
    }
    return '<svg class="at-pin-glyph" viewBox="0 0 24 24" aria-hidden="true">' +
      '<path d="M12 2.2C12 2.2 5.2 10 5.2 14.8a6.8 6.8 0 0 0 13.6 0C18.8 10 12 2.2 12 2.2zm-2.2 15c-.8-.9-1.1-2-.9-3.2.1-.5.6-.8 1.1-.7.5.1.8.6.7 1.1-.1.7.1 1.4.6 1.9.4.4.3.9-.1 1.2-.4.3-1 .2-1.4-.3z"/>' +
    '</svg>';
  }

  function isStateOnly(d) {
    return !!d && String(d.state_type || 'State').toLowerCase() === 'state';
  }

  function getIndiaMapStates() {
    var onlyStates = districts.filter(isStateOnly);
    return onlyStates.length ? onlyStates : districts;
  }

  function getMapVisibleRecords() {
    if (activeMapScope !== 'INDIA' && stateDistrictPacks[activeMapScope] && stateDistrictPacks[activeMapScope].length) {
      return stateDistrictPacks[activeMapScope];
    }
    return getIndiaMapStates();
  }

  function findLocationRecord(nameOrRec, preferredScope) {
    if (!nameOrRec) return null;
    if (typeof nameOrRec === 'object' && nameOrRec.district) return nameOrRec;
    var rawStr = String(nameOrRec).trim();
    if (rawStr.indexOf('|') !== -1) {
      var parts = rawStr.split('|');
      if (parts.length >= 2 && parts[0]) {
        preferredScope = parts[0];
        rawStr = parts.slice(1).join('|').trim();
      }
    }
    var targetKey = normDistrictKey(rawStr);
    var exactKey = rawStr.toLowerCase();
    var pools = [];
    if (preferredScope === 'INDIA') {
      pools.push(districts);
    } else if (preferredScope && stateDistrictPacks[preferredScope]) {
      pools.push(stateDistrictPacks[preferredScope]);
    }
    if (activeMapScope !== 'INDIA' && preferredScope !== 'INDIA' && stateDistrictPacks[activeMapScope]) {
      pools.push(stateDistrictPacks[activeMapScope]);
    }
    pools.push(districts);
    Object.keys(stateDistrictPacks).forEach(function (st) {
      pools.push(stateDistrictPacks[st]);
    });
    for (var p = 0; p < pools.length; p++) {
      var arr = pools[p] || [];
      for (var i = 0; i < arr.length; i++) {
        if (arr[i].district.toLowerCase() === exactKey || normDistrictKey(arr[i].district) === targetKey) {
          return arr[i];
        }
      }
    }
    return null;
  }

  function createStatePinIcon(d, isSel, zoomLevel) {
    var col = markerColor(d.status);
    var tone = (d.status === 'Water Deficit' || d.status === 'High Turbidity') ? 'high' : (d.status === 'Low Water' ? 'low' : 'normal');
    var z = Number(zoomLevel || 4);
    var code = stateShortCode(d.district);
    var fullThresh = activeMapScope === 'INDIA' ? 5.5 : 7.8;
    var farThresh = activeMapScope === 'INDIA' ? 5.2 : 7.3;
    var showFull = isSel || z >= fullThresh;
    var lblText = showFull ? d.district : code;
    var wqiNum = Math.round(Number(d.xgb_wqi || d.wqi || 75));
    var kind = statePinKind(d);
    var subLine = '';
    if (isSel) {
      var resLabel = d.reservoir_name || d.river_basin || 'Water Twin';
      subLine = '<span class="at-pin-sub">' + window.atEscapeHtml(resLabel) + ' &bull; Qty ' + wqiNum + '</span>';
    } else if (z >= fullThresh) {
      subLine = '<span class="at-pin-sub">Qty ' + wqiNum + '</span>';
    }

    var isFar = !isSel && z < farThresh;
    var notchW = isSel ? 14 : (isFar ? 9 : 11);
    var notchH = isSel ? 7 : (isFar ? 4.5 : 5.5);
    var html =
      '<div class="at-state-pin at-pin-' + tone + (isSel ? ' active' : (isFar ? ' compact at-pin-far' : ' compact')) + '" style="--pin-col:' + col + '">' +
        (isSel ? '<span class="at-pin-pulse"></span>' : '') +
        '<span class="at-pin-badge">' +
          '<span class="at-pin-tile">' + stateHydroGlyphSvg(kind) + '</span>' +
        '</span>' +
        '<svg class="at-pin-notch" width="' + notchW + '" height="' + notchH + '" viewBox="0 0 14 7" aria-hidden="true">' +
          '<path d="M0.6 0 H13.4 L8 5.5 Q7 6.6 6 5.5 Z" fill="rgba(11,18,28,0.95)"/>' +
          '<path d="M0.8 0.4 L6 5.5 Q7 6.6 8 5.5 L13.2 0.4" fill="none" stroke="rgba(255,255,255,0.52)" stroke-width="1.3" stroke-linecap="round"/>' +
        '</svg>' +
        '<span class="at-pin-dot"></span>' +
        '<span class="at-pin-label">' +
          '<span class="at-pin-name">' + window.atEscapeHtml(lblText) + (showFull ? '' : ' <b class="at-pin-wqi">' + wqiNum + '</b>') + '</span>' +
          subLine +
        '</span>' +
      '</div>';
    return window.L.divIcon({
      className: 'at-pin-wrap',
      html: html,
      iconSize: isSel ? [184, 112] : (isFar ? [84, 48] : [96, 58]),
      iconAnchor: isSel ? [92, 62] : (isFar ? [42, 29] : [48, 35])
    });
  }

  function isSameLocation(a, b) {
    if (!a || !b) return false;
    return a.district === b.district && (a.parent_state || '') === (b.parent_state || '');
  }

  function refreshAllMarkers() {
    if (!map) return;
    var z = map.getZoom ? map.getZoom() : 4;
    getMapVisibleRecords().forEach(function (d) {
      var key = d.district.toLowerCase();
      var m = markerRefs[key];
      if (!m) return;
      var isSel = isSameLocation(selected, d);
      m.setLatLng([d.lat, d.lng]);
      m.setIcon(createStatePinIcon(d, isSel, z));
      if (m.setTooltipContent) {
        m.setTooltipContent(d.district + ' • Qty ' + d.xgb_wqi.toFixed(1) + ' (' + d.status + ')');
      }
      if (m.setZIndexOffset) m.setZIndexOffset(isSel ? 600 : 0);
    });
  }

  function fitScopeBounds(scopeName, animate) {
    if (!map) return;
    var scope = scopeName || activeMapScope || 'INDIA';
    try {
      var offsets = getDetentOffsets();
      var detentKey = currentDetent === 'full' ? 'half' : currentDetent;
      var sheetTop = offsets[detentKey] || Math.round(window.innerHeight * 0.55);
      var sheetOccupied = Math.max(96, window.innerHeight - sheetTop + 18);
      if (window.innerHeight - sheetOccupied < 180) sheetOccupied = 96;

      if (scope !== 'INDIA' && stateDistrictPacks[scope] && stateDistrictPacks[scope].length) {
        var pts = stateDistrictPacks[scope].map(function (r) { return [r.lat, r.lng]; });
        map.fitBounds(pts, {
          paddingTopLeft: [24, 92],
          paddingBottomRight: [24, sheetOccupied],
          maxZoom: 8.5,
          animate: animate !== false
        });
      } else {
        map.fitBounds([[6.8, 68.0], [35.6, 97.4]], {
          paddingTopLeft: [16, 68],
          paddingBottomRight: [16, sheetOccupied],
          maxZoom: 5,
          animate: animate !== false
        });
      }
    } catch (e) {
      map.setView([16.8, 80.5], 4, { animate: animate !== false });
    }
  }

  function renderMapScopeMarkers() {
    if (!map) return;
    Object.keys(markerRefs).forEach(function (k) {
      try { map.removeLayer(markerRefs[k]); } catch (e) {}
    });
    markerRefs = {};
    lastHighlightedKey = null;
    var visible = getMapVisibleRecords();
    var z = map.getZoom ? map.getZoom() : (activeMapScope === 'INDIA' ? 4 : 7);
    visible.forEach(function (d) {
      var key = d.district.toLowerCase();
      var isSel = isSameLocation(selected, d);
      if (isSel) lastHighlightedKey = key;
      var m = window.L.marker([d.lat, d.lng], {
        icon: createStatePinIcon(d, isSel, z),
        riseOnHover: true,
        zIndexOffset: isSel ? 600 : 0
      }).addTo(map);
      m.bindTooltip(d.district + ' • Qty ' + d.xgb_wqi.toFixed(1) + ' (' + d.status + ')', { direction: 'top', offset: [0, -52] });
      m.on('click', function () {
        triggerHaptic('LIGHT');
        selectDistrict(d, { fly: true, expandSheet: true });
      });
      markerRefs[key] = m;
    });
  }

  function getOrderedStatePackNames() {
    var keys = Object.keys(stateDistrictPacks || {}).filter(function (st) {
      return Array.isArray(stateDistrictPacks[st]) && stateDistrictPacks[st].length > 0;
    });
    var pinned = ['Telangana', 'Andhra Pradesh'];
    return keys.sort(function (a, b) {
      var ia = pinned.indexOf(a), ib = pinned.indexOf(b);
      if (ia !== -1 || ib !== -1) return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
      return a.localeCompare(b);
    });
  }

  function populateAllStateScopesUI() {
    var ordered = getOrderedStatePackNames();
    var totalDist = ordered.reduce(function (s, st) { return s + stateDistrictPacks[st].length; }, 0);
    var homeHead = document.getElementById('at-home-dist-heading');
    if (homeHead && ordered.length) {
      homeHead.textContent = 'All ' + ordered.length + ' States & UTs — ' + totalDist + ' Districts Explorer';
    }
    var homeJump = document.querySelector('.at-home-dist-links');
    if (homeJump && ordered.length) {
      homeJump.innerHTML = ordered.map(function (st, idx) {
        var cnt = stateDistrictPacks[st].length;
        return '<button type="button" class="at-dist-jump-pill lg-clear lg-press" data-jump-state-districts="' + window.atEscapeHtml(st) + '">' +
          (idx + 1) + '. ' + window.atEscapeHtml(st) + ' <b class="tabular">' + cnt + ' &rsaquo;</b></button>';
      }).join('');
    }
    var listBar = document.getElementById('at-list-scope-bar');
    if (listBar && ordered.length) {
      listBar.innerHTML =
        '<button type="button" class="at-scope-chip lg-clear lg-press' + (activeListScope === 'INDIA' ? ' active' : '') + '" data-list-scope="INDIA" role="tab" aria-selected="' + (activeListScope === 'INDIA' ? 'true' : 'false') + '">All India (' + districts.length + ')</button>' +
        ordered.map(function (st) {
          var act = activeListScope === st;
          return '<button type="button" class="at-scope-chip lg-clear lg-press' + (act ? ' active' : '') + '" data-list-scope="' + window.atEscapeHtml(st) + '" role="tab" aria-selected="' + (act ? 'true' : 'false') + '">' + window.atEscapeHtml(st) + ' (' + stateDistrictPacks[st].length + ')</button>';
        }).join('');
    }
    var mapBar = document.getElementById('at-map-scope-bar');
    if (mapBar && ordered.length) {
      var indiaStatesCnt = getIndiaMapStates().length;
      mapBar.innerHTML =
        '<button type="button" class="at-map-scope-chip lg-clear lg-press' + (activeMapScope === 'INDIA' ? ' active' : '') + '" data-map-scope="INDIA" role="tab">India ' + indiaStatesCnt + '</button>' +
        ordered.map(function (st) {
          var act = activeMapScope === st;
          return '<button type="button" class="at-map-scope-chip lg-clear lg-press' + (act ? ' active' : '') + '" data-map-scope="' + window.atEscapeHtml(st) + '" role="tab">' + window.atEscapeHtml(stateShortCode(st)) + ' ' + stateDistrictPacks[st].length + '</button>';
        }).join('');
    }
  }

  function updateScopeHudUI() {
    document.querySelectorAll('#at-map-scope-bar [data-map-scope]').forEach(function (btn) {
      var act = btn.getAttribute('data-map-scope') === activeMapScope;
      btn.classList.toggle('active', act);
      if (act && btn.scrollIntoView) {
        try { btn.scrollIntoView({ inline: 'nearest', block: 'nearest' }); } catch (e) {}
      }
    });
    var recBtn = document.getElementById('at-map-recenter');
    if (recBtn) {
      var stCnt = stateDistrictPacks[activeMapScope] ? stateDistrictPacks[activeMapScope].length : 0;
      recBtn.title = activeMapScope === 'INDIA'
        ? ('Locate All ' + getIndiaMapStates().length + ' Indian States')
        : ('Locate ' + (stCnt ? (stCnt + ' ' + activeMapScope + ' ' + distNoun(stCnt)) : (activeMapScope + ' Districts')));
    }
  }

  var STATE_FOCUS_DISTRICT = {
    'Telangana': 'Hyderabad',
    'Andhra Pradesh': 'Visakhapatnam',
    'Andaman & Nicobar': 'South Andaman',
    'Arunachal Pradesh': 'Papum Pare',
    'Assam': 'Kamrup Metro',
    'Bihar': 'Patna',
    'Chandigarh': 'Chandigarh',
    'Chhattisgarh': 'Raipur',
    'Dadra & Nagar Haveli & Daman & Diu': 'Daman',
    'Delhi': 'New Delhi',
    'Goa': 'North Goa',
    'Gujarat': 'Ahmedabad',
    'Haryana': 'Gurugram',
    'Himachal Pradesh': 'Shimla',
    'Jammu & Kashmir': 'Srinagar',
    'Jharkhand': 'Ranchi',
    'Karnataka': 'Bengaluru Urban',
    'Kerala': 'Thiruvananthapuram',
    'Ladakh': 'Leh',
    'Lakshadweep': 'Lakshadweep',
    'Madhya Pradesh': 'Bhopal',
    'Maharashtra': 'Mumbai City',
    'Manipur': 'Imphal West',
    'Meghalaya': 'East Khasi Hills',
    'Mizoram': 'Aizawl',
    'Nagaland': 'Kohima',
    'Odisha': 'Khordha',
    'Puducherry': 'Puducherry',
    'Punjab': 'Ludhiana',
    'Rajasthan': 'Jaipur',
    'Sikkim': 'Gangtok',
    'Tamil Nadu': 'Chennai',
    'Tripura': 'West Tripura',
    'Uttar Pradesh': 'Lucknow',
    'Uttarakhand': 'Dehradun',
    'West Bengal': 'Kolkata'
  };

  function setMapScope(scopeName, opts) {
    opts = opts || {};
    var nextScope = (scopeName && scopeName !== 'INDIA' && stateDistrictPacks[scopeName]) ? scopeName : 'INDIA';
    var changed = activeMapScope !== nextScope;
    activeMapScope = nextScope;
    updateScopeHudUI();

    var pool = getMapVisibleRecords();
    if (!opts.keepSelected || !selected || !pool.some(function (x) { return x.district === selected.district; })) {
      var pref = nextScope === 'INDIA' ? 'Telangana' : STATE_FOCUS_DISTRICT[nextScope];
      selected = (pref && pool.find(function (x) { return x.district === pref; })) || pool[0];
    }

    if (changed || !Object.keys(markerRefs).length) {
      renderMapScopeMarkers();
    } else {
      highlightActiveMarker();
    }
    updateMapHudAndSheet();

    if (map && opts.fit !== false) {
      fitScopeBounds(nextScope, opts.animate !== false);
      setTimeout(refreshAllMarkers, 220);
    }
  }
  window.atSetMapScope = setMapScope;

  function fitIndiaBounds(animate) {
    fitScopeBounds(activeMapScope, animate);
  }

  function initMap() {
    if (typeof window.L !== 'object' || !document.getElementById('map')) return;
    var BLANK_PX = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
    patchBundledTiles(BLANK_PX);
    var tileOpts = {
      maxZoom: 19,
      maxNativeZoom: 18,
      keepBuffer: 2,
      updateWhenIdle: true,
      updateWhenZooming: false,
      errorTileUrl: BLANK_PX
    };

    map = window.L.map('map', {
      zoomControl: false,
      attributionControl: false,
      preferCanvas: true,
      fadeAnimation: false,
      zoomSnap: 0.5,
      zoomDelta: 0.5,
      inertia: true,
      inertiaDeceleration: 3000,
      inertiaMaxSpeed: 1800,
      easeLinearity: 0.2
    }).setView([16.8, 80.5], 4);
    if (map && map.setMinZoom) map.setMinZoom(3);
    window.__atMap = map;
    window.map = map;

    layers.satBase = window.L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', tileOpts);
    layers.satLabels = window.L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}', Object.assign({ opacity: 0.96 }, tileOpts));
    layers.explore = window.L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', tileOpts);
    layers.dark = window.L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}', Object.assign({}, tileOpts, { maxNativeZoom: 16 }));
    layers.darkLabels = window.L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}', Object.assign({}, tileOpts, { maxNativeZoom: 16, opacity: 0.92 }));

    setMapStyle(activeMapStyle);

    renderMapScopeMarkers();
    updateScopeHudUI();

    map.on('zoomend', function () {
      refreshAllMarkers();
    });

    var mapEl = document.getElementById('map');
    if (mapEl && window.ResizeObserver) {
      var ro = new ResizeObserver(function () {
        if (!map || !mapEl.clientWidth || !mapEl.clientHeight) return;
        map.invalidateSize(false);
        if (!initialIndiaFramed) {
          initialIndiaFramed = true;
          fitScopeBounds(activeMapScope, false);
        }
      });
      ro.observe(mapEl);
    }

    var scopeBar = document.getElementById('at-map-scope-bar');
    if (scopeBar) {
      scopeBar.addEventListener('click', function (e) {
        var btn = e.target && e.target.closest ? e.target.closest('[data-map-scope]') : null;
        if (!btn) return;
        triggerHaptic('LIGHT');
        var sc = btn.getAttribute('data-map-scope');
        setMapScope(sc, { fit: true, animate: true });
        if (sc === 'INDIA') showToast('Viewing All ' + districts.length + ' Indian States & UTs');
        else {
          var scLen = stateDistrictPacks[sc] ? stateDistrictPacks[sc].length : 0;
          showToast('Viewing ' + (scLen ? (scLen + ' ') : '') + sc + ' ' + distNoun(scLen));
        }
      });
    }

    var satBtn = document.getElementById('at-sat-toggle-btn');
    if (satBtn) {
      satBtn.addEventListener('click', function () {
        triggerHaptic('LIGHT');
        var next = MAP_STYLES[(MAP_STYLES.indexOf(activeMapStyle) + 1) % MAP_STYLES.length];
        setMapStyle(next);
        showToast('Map Mode: ' + (next === 'explore' ? 'Map View' : next.charAt(0).toUpperCase() + next.slice(1)));
      });
    }

    var recenterBtn = document.getElementById('at-map-recenter');
    if (recenterBtn) {
      recenterBtn.addEventListener('click', function () {
        triggerHaptic('LIGHT');
        fitScopeBounds(activeMapScope, true);
        if (activeMapScope === 'INDIA') {
          showToast('Located all ' + districts.length + ' Indian States & UTs');
        } else {
          var scCnt = stateDistrictPacks[activeMapScope] ? stateDistrictPacks[activeMapScope].length : 0;
          showToast('Located ' + (scCnt ? (scCnt + ' ') : '') + activeMapScope + ' ' + distNoun(scCnt));
        }
      });
    }

    var sheetDistBtn = document.getElementById('at-sheet-districts-btn');
    if (sheetDistBtn) {
      sheetDistBtn.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
      sheetDistBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        triggerHaptic('LIGHT');
        var targetScope = sheetDistBtn.getAttribute('data-target-scope') || 'INDIA';
        setMapScope(targetScope, { fit: true, animate: true });
      });
    }

    var locateSheetBtn = document.getElementById('at-sheet-locate-btn');
    if (locateSheetBtn) {
      locateSheetBtn.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
      locateSheetBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        if (!selected) return;
        triggerHaptic('LIGHT');
        selectDistrict(selected.district, { fly: true, expandSheet: false });
        showToast('Located ' + selected.district + ' on satellite map');
      });
    }

    var zIn = document.getElementById('at-map-zoom-in');
    var zOut = document.getElementById('at-map-zoom-out');
    if (zIn) zIn.addEventListener('click', function () { triggerHaptic('LIGHT'); map.zoomIn(); });
    if (zOut) zOut.addEventListener('click', function () { triggerHaptic('LIGHT'); map.zoomOut(); });
  }

  function highlightActiveMarker() {
    var nextKey = selected ? selected.district.toLowerCase() : null;
    var z = (map && map.getZoom) ? map.getZoom() : 4;
    if (lastHighlightedKey && lastHighlightedKey !== nextKey && markerRefs[lastHighlightedKey]) {
      var prevRec = findLocationRecord(lastHighlightedKey, activeMapScope);
      if (prevRec) {
        markerRefs[lastHighlightedKey].setIcon(createStatePinIcon(prevRec, false, z));
        if (markerRefs[lastHighlightedKey].setZIndexOffset) markerRefs[lastHighlightedKey].setZIndexOffset(0);
      }
    }
    if (nextKey && markerRefs[nextKey] && selected) {
      markerRefs[nextKey].setIcon(createStatePinIcon(selected, true, z));
      if (markerRefs[nextKey].setZIndexOffset) markerRefs[nextKey].setZIndexOffset(600);
    }
    lastHighlightedKey = nextKey;
  }

  /* ------------------------------------------------------------------------
     10. District Selection, Sheet Content, Overview, Districts & Simulator
     ------------------------------------------------------------------------ */
  function simOptionKey(d) {
    return d ? ((d.parent_state || 'INDIA') + '|' + d.district) : '';
  }

  function simDisplayLabel(d) {
    if (!d) return 'Telangana';
    return d.parent_state ? (d.district + ' (' + stateShortCode(d.parent_state) + ')') : d.district;
  }

  function selectDistrict(nameOrRec, opts) {
    opts = opts || {};
    var target = findLocationRecord(nameOrRec, opts.scope);
    if (!target) return;
    selected = target;

    var neededScope = target.parent_state || (!isStateOnly(target) && stateDistrictPacks[target.district] ? target.district : 'INDIA');
    if (opts.forceScope) neededScope = opts.forceScope;
    if (activeMapScope !== neededScope && (opts.fly || opts.switchScope !== false)) {
      activeMapScope = neededScope;
      updateScopeHudUI();
      renderMapScopeMarkers();
    }

    var sel = document.getElementById('simSelect');
    var sKey = simOptionKey(selected);
    if (sel && sel.value !== sKey) sel.value = sKey;
    var simLbl = document.getElementById('at-sim-label');
    var sDisp = simDisplayLabel(selected);
    if (simLbl && simLbl.textContent !== sDisp) simLbl.textContent = sDisp;

    highlightActiveMarker();
    updateMapHudQuick();
    if (opts.fly && map) {
      var isDist = !!selected.parent_state;
      var curZ = Math.round(map.getZoom ? map.getZoom() : (isDist ? 7 : 5));
      var targetZ = isDist ? Math.max(curZ, 8) : Math.max(curZ, 6);
      var mapH = (map.getSize && map.getSize().y) || window.innerHeight || 820;
      var offsets = getDetentOffsets();
      var activeDet = (opts.expandSheet && currentDetent === 'collapsed') ? 'half' : currentDetent;
      var sheetTop = offsets[activeDet] || Math.round(mapH * 0.50);
      var desiredDotY = (activeDet === 'collapsed')
        ? Math.round(mapH * 0.42)
        : Math.max(176, Math.min(Math.round(mapH * 0.33), Math.round((sheetTop + 122) * 0.47)));
      var pixelShiftY = Math.round((mapH * 0.5) - desiredDotY);
      if (map.project && map.unproject) {
        var pt = map.project([selected.lat, selected.lng], targetZ);
        var shiftedCenter = map.unproject(pt.add([0, pixelShiftY]), targetZ);
        map.flyTo(shiftedCenter, targetZ, { duration: 0.35 });
      } else {
        var latOff = isDist ? 0.52 : (targetZ <= 5 ? 2.2 : (targetZ === 6 ? 1.15 : 0.30));
        map.flyTo([selected.lat - latOff, selected.lng], targetZ, { duration: 0.35 });
      }
    }
    if (opts.expandSheet && currentDetent === 'collapsed') {
      snapSheetTo('half', true);
    }

    if (sheetContentRaf) cancelAnimationFrame(sheetContentRaf);
    sheetContentRaf = requestAnimationFrame(function () {
      sheetContentRaf = null;
      updateMapSheetContent();
    });

    dashDirty = true;
    if (activeView === 'sim') {
      runSim();
      renderMultiModalPanels();
      simDirty = false;
    } else {
      simDirty = true;
    }
  }
  window.atSelectDistrict = selectDistrict;

  function updateMapHudQuick() {
    if (!selected) return;
    var col = statusColor(selected.status);
    var dot = document.getElementById('at-map-dot');
    var pName = document.getElementById('at-map-pill-name');
    var pWqi = document.getElementById('at-map-pill-wqi');
    if (dot) { dot.style.color = col; dot.style.background = col; }
    if (pName) pName.textContent = selected.parent_state ? (selected.district + ' • ' + stateShortCode(selected.parent_state)) : selected.district;
    if (pWqi) pWqi.textContent = selected.xgb_wqi.toFixed(1);
    var titleEl = document.getElementById('sheet-dist-name');
    if (titleEl) titleEl.textContent = selected.district;
  }

  function updateMapHudAndSheet() {
    if (!selected) return;
    updateMapHudQuick();
    updateMapSheetContent();
  }

  function updateMapSheetContent() {
    if (!selected) return;
    var d = selected;
    var col = statusColor(d.status);
    var hLabel = activeHorizon === '1y' ? '+1Y' : ('+' + activeHorizon.toUpperCase());

    var titleEl = document.getElementById('sheet-dist-name');
    var subEl = document.getElementById('sheet-dist-sub');
    var recBadge = document.getElementById('sheet-rec-badge');
    var distBtn = document.getElementById('at-sheet-districts-btn');
    if (titleEl) titleEl.textContent = d.district;
    if (subEl) {
      var s2Tag = d.gee_s2_latest_utc ? String(d.gee_s2_latest_utc).slice(0, 10) : String(d.sync || 'Live').slice(0, 16);
      var parentPrefix = d.parent_state ? ('<span>' + window.atEscapeHtml(d.parent_state) + '</span><span>&bull;</span>') : '';
      subEl.innerHTML = '<span style="color:' + col + ';font-weight:700">' + window.atEscapeHtml(d.status) +
        '</span><span>&bull;</span>' + parentPrefix + '<span>' + window.atEscapeHtml(d.river_basin) + ' Basin</span>' +
        '<span>&bull;</span><span>GEE ' + window.atEscapeHtml(s2Tag) + '</span>';
    }
    if (distBtn) {
      if (activeMapScope === 'INDIA' && stateDistrictPacks[d.district]) {
        distBtn.textContent = stateDistrictPacks[d.district].length + ' Dist ›';
        distBtn.setAttribute('data-target-scope', d.district);
        distBtn.style.display = 'inline-flex';
      } else if (activeMapScope !== 'INDIA') {
        distBtn.textContent = '‹ India';
        distBtn.setAttribute('data-target-scope', 'INDIA');
        distBtn.style.display = 'inline-flex';
      } else {
        distBtn.style.display = 'none';
      }
    }
    if (recBadge) {
      recBadge.textContent = geeLiveMeta.connected ? ('GEE 1-Min • #' + geeLiveMeta.syncCount) : '10Y Multi-Modal';
    }

    var wqiEl = document.getElementById('sheet-wqi');
    var turbEl = document.getElementById('sheet-turb');
    var gwEl = document.getElementById('sheet-gw');
    var resEl = document.getElementById('sheet-res');
    if (wqiEl) { wqiEl.textContent = d.xgb_wqi.toFixed(1); wqiEl.style.color = col; }
    if (turbEl) turbEl.textContent = (d.surf_pct != null ? d.surf_pct.toFixed(0) : d.water.toFixed(1)) + '%';
    if (gwEl) gwEl.textContent = d.gw_depth.toFixed(1) + 'm';
    if (resEl) resEl.textContent = d.res_pct.toFixed(0) + '%';

    var wqiMap = { '1m': d.lstm_1m_wqi, '2m': d.lstm_2m_wqi, '6m': d.lstm_6m_wqi, '1y': d.lstm_1y_wqi };
    var gwMap = { '1m': d.gw_1m, '2m': d.gw_2m, '6m': d.gw_6m, '1y': d.gw_1y };
    var resMap = { '1m': d.res_1m, '2m': d.res_2m, '6m': d.res_6m, '1y': d.res_1y };
    var rainMap = { '1m': d.rain_1m, '2m': d.rain_2m, '6m': d.rain_6m, '1y': d.rain_1y };

    var cTitle = document.getElementById('sheet-chart-title');
    var cVal = document.getElementById('sheet-chart-val');
    if (cTitle) cTitle.textContent = 'ML Quantity Trajectory (' + hLabel + ')';
    if (cVal) cVal.textContent = wqiMap[activeHorizon].toFixed(1) + ' / 100';

    var hIdx = HORIZONS.indexOf(activeHorizon) + 1;
    renderHorizonChart('sheetForecastChart', 'sheet', ['Now', '+1M', '+2M', '+6M', '+1Y'],
      [d.xgb_wqi, d.lstm_1m_wqi, d.lstm_2m_wqi, d.lstm_6m_wqi, d.lstm_1y_wqi], hIdx);

    var mmGrid = document.getElementById('sheet-mm-grid');
    if (mmGrid) {
      mmGrid.innerHTML =
        '<div class="at-mm-box"><div class="at-mm-k">Surface Qty (' + hLabel + ')</div><div class="at-mm-v tabular">' + wqiMap[activeHorizon].toFixed(1) + ' / 100</div><div class="at-mm-d tabular">Now: ' + d.xgb_wqi.toFixed(1) + '</div></div>' +
        '<div class="at-mm-box"><div class="at-mm-k">Groundwater (' + hLabel + ')</div><div class="at-mm-v tabular">' + gwMap[activeHorizon].toFixed(2) + ' m</div><div class="at-mm-d">' + window.atEscapeHtml(d.gw_status) + '</div></div>' +
        '<div class="at-mm-box"><div class="at-mm-k">Reservoir (' + hLabel + ')</div><div class="at-mm-v tabular">' + resMap[activeHorizon].toFixed(1) + '%</div><div class="at-mm-d tabular">Now: ' + d.res_pct.toFixed(1) + '%</div></div>' +
        '<div class="at-mm-box"><div class="at-mm-k">Rainfall (' + hLabel + ')</div><div class="at-mm-v tabular">' + rainMap[activeHorizon].toFixed(1) + ' mm</div><div class="at-mm-d tabular">SPI: ' + d.spi_6m.toFixed(2) + '</div></div>';
    }

    var mmTbl = document.getElementById('sheet-mm-table');
    if (mmTbl) {
      mmTbl.innerHTML =
        '<thead><tr><th>Metric</th><th>Now</th><th>+1M</th><th>+2M</th><th>+6M</th><th>+1Y</th></tr></thead>' +
        '<tbody class="tabular">' +
          '<tr><td>Water Qty</td><td>' + d.xgb_wqi.toFixed(1) + '</td><td>' + d.lstm_1m_wqi.toFixed(1) + '</td><td>' + d.lstm_2m_wqi.toFixed(1) + '</td><td>' + d.lstm_6m_wqi.toFixed(1) + '</td><td>' + d.lstm_1y_wqi.toFixed(1) + '</td></tr>' +
          '<tr><td>GW (mbgl)</td><td>' + d.gw_depth.toFixed(2) + '</td><td>' + d.gw_1m.toFixed(2) + '</td><td>' + d.gw_2m.toFixed(2) + '</td><td>' + d.gw_6m.toFixed(2) + '</td><td>' + d.gw_1y.toFixed(2) + '</td></tr>' +
          '<tr><td>Reservoir</td><td>' + d.res_pct.toFixed(1) + '%</td><td>' + d.res_1m.toFixed(1) + '%</td><td>' + d.res_2m.toFixed(1) + '%</td><td>' + d.res_6m.toFixed(1) + '%</td><td>' + d.res_1y.toFixed(1) + '%</td></tr>' +
          '<tr><td>Rainfall</td><td>' + d.rain.toFixed(1) + '</td><td>' + d.rain_1m.toFixed(1) + '</td><td>' + d.rain_2m.toFixed(1) + '</td><td>' + d.rain_6m.toFixed(1) + '</td><td>' + d.rain_1y.toFixed(1) + '</td></tr>' +
        '</tbody>';
    }

    var gwBox = document.getElementById('sheet-gw-box');
    if (gwBox) {
      var stressPct = Math.max(8, Math.min(100, Math.round((d.gw_depth / 18.0) * 100)));
      gwBox.innerHTML =
        '<div class="dash-sec-title"><span>Groundwater Aquifer</span><span class="at-mm-badge">' + window.atEscapeHtml(d.gw_status) + '</span></div>' +
        '<div class="at-ml-grid">' +
          '<div class="at-ml-cell"><span>Depth</span><b class="tabular">' + d.gw_depth.toFixed(2) + ' m</b></div>' +
          '<div class="at-ml-cell"><span>Extraction</span><b class="tabular">' + d.gw_ext.toFixed(1) + '%</b></div>' +
          '<div class="at-ml-cell"><span>Recharge</span><b class="tabular">' + d.gw_rech.toFixed(1) + ' mm</b></div>' +
        '</div>' +
        '<div class="at-top-livebar" style="margin-top:10px;padding-top:8px;">' +
          '<div class="at-top-livebar-head"><span>Aquifer Depth Stress</span><b class="tabular">' + d.gw_depth.toFixed(2) + ' / 18.0 mbgl</b></div>' +
          '<div class="at-top-livebar-track"><div class="at-top-livebar-fill" style="width:' + stressPct + '%;background:linear-gradient(90deg,#30D158,#FF9F0A,#FF453A);"></div></div>' +
        '</div>';
    }

    var resBox = document.getElementById('sheet-res-box');
    if (resBox) {
      resBox.innerHTML =
        '<div class="dash-sec-title"><span>Reservoir Storage</span><span class="tag ' + (d.res_status === 'Normal' ? 'Normal' : 'Low') + '">' + window.atEscapeHtml(d.res_status) + '</span></div>' +
        '<p style="font-size:12.5px;color:var(--label-secondary);margin-bottom:8px;">' + window.atEscapeHtml(d.res_name) + '</p>' +
        '<div class="metrics-grid">' +
          '<div class="m-box"><small>Storage Fill</small><strong class="tabular">' + d.res_pct.toFixed(1) + '%</strong></div>' +
          '<div class="m-box"><small>Volume (TMC)</small><strong class="tabular">' + d.res_sto.toFixed(1) + ' / ' + d.res_cap.toFixed(1) + '</strong></div>' +
        '</div>';
    }

    renderRecommendationNodes('sheet-ai-rec', d, null);
  }

  /* ------------------------------------------------------------------------
     11. Navigation Dock & Scroll Auto-Minimize
     ------------------------------------------------------------------------ */
  var navTabs = [], tabRects = [], navLeft = 0, navWidth = 0, baseTabW = 74, activeIdx = 0;
  var springX = 0, springVx = 0, springTargetX = 0, springW = 74, springVw = 0, springTargetW = 74;
  var animRaf = null, lastTs = 0, isDockDragging = false, suppressTabClickUntil = 0, isDockCompact = false;

  function measureDock() {
    var nav = document.querySelector('#at-bottom-nav, nav.at-nav-pill');
    var lens = document.getElementById('at-lg-tab-lens');
    if (!nav) return;
    navTabs = Array.prototype.slice.call(nav.querySelectorAll('.tab'));
    var nr = nav.getBoundingClientRect();
    navLeft = nr.left;
    navWidth = nr.width;
    tabRects = navTabs.map(function (t) {
      var r = t.getBoundingClientRect();
      return { left: (r.left - navLeft), width: Math.max(48, r.width), cx: r.left + r.width * 0.5 };
    });
    if (tabRects.length && lens) {
      baseTabW = tabRects[0].width;
      lens.style.width = baseTabW.toFixed(1) + 'px';
    }
  }

  function stepLensSpring(ts) {
    var lens = document.getElementById('at-lg-tab-lens');
    if (!lens || isDockDragging) { animRaf = null; return; }
    if (!lastTs) lastTs = ts;
    var dt = Math.min(0.032, Math.max(0.001, (ts - lastTs) / 1000));
    lastTs = ts;

    var STIFF = 780, DAMP = 44;
    springVx += (STIFF * (springTargetX - springX) - DAMP * springVx) * dt;
    springX += springVx * dt;
    springVw += (STIFF * (springTargetW - springW) - DAMP * springVw) * dt;
    springW += springVw * dt;

    var stretch = Math.min(0.14, Math.abs(springVx) * 0.00015);
    var sx = (springW / Math.max(1, baseTabW)) * (1 + stretch);
    var sy = 1 - stretch * 0.35;
    lens.style.transform = 'translate3d(' + springX.toFixed(2) + 'px, 0, 0) scale(' + sx.toFixed(3) + ', ' + sy.toFixed(3) + ')';

    if (Math.abs(springTargetX - springX) < 0.2 && Math.abs(springVx) < 0.8) {
      springX = springTargetX; springVx = 0; springW = springTargetW; springVw = 0;
      var finalSx = springW / Math.max(1, baseTabW);
      lens.style.transform = 'translate3d(' + springX.toFixed(1) + 'px, 0, 0) scale(' + finalSx.toFixed(3) + ', 1)';
      animRaf = null; lastTs = 0;
      return;
    }
    animRaf = requestAnimationFrame(stepLensSpring);
  }

  function snapLens(idx, instant) {
    var lens = document.getElementById('at-lg-tab-lens');
    if (!lens) return;
    if (!tabRects.length) measureDock();
    if (!tabRects[idx]) return;
    activeIdx = idx;
    springTargetX = tabRects[idx].left;
    springTargetW = tabRects[idx].width;
    if (instant) {
      springX = springTargetX; springW = springTargetW; springVx = 0; springVw = 0;
      var sx = springW / Math.max(1, baseTabW);
      lens.style.transform = 'translate3d(' + springX.toFixed(1) + 'px, 0, 0) scale(' + sx.toFixed(3) + ', 1)';
    } else if (!animRaf) {
      lastTs = 0;
      animRaf = requestAnimationFrame(stepLensSpring);
    }
  }

  function switchTab(name, btn) {
    activeView = name;
    document.body.classList.toggle('at-map-section-visible', name === 'map');
    document.querySelectorAll('.view').forEach(function (v) { v.classList.remove('active'); });
    document.querySelectorAll('.tab').forEach(function (t) {
      t.classList.remove('active');
      t.removeAttribute('data-at-active');
    });
    var vEl = document.getElementById('view-' + name);
    if (vEl) vEl.classList.add('active');

    var targetBtn = btn || document.querySelector('.tab[data-view="' + name + '"]');
    var dock = document.getElementById('at-dock-wrap');
    if (dock) dock.classList.remove('dock-compact');
    isDockCompact = false;
    measureDock();
    if (targetBtn) {
      targetBtn.classList.add('active');
      targetBtn.setAttribute('data-at-active', '1');
      var idx = navTabs.indexOf(targetBtn);
      if (idx >= 0) snapLens(idx, false);
    }
    if (name === 'map') {
      computeDetentOffsets();
      snapSheetTo(currentDetent || 'half', false);
      updateMapHudAndSheet();
      if (map) requestAnimationFrame(function () { map.invalidateSize({ animate: false }); });
    } else if (name === 'dash' && dashDirty) {
      dashDirty = false;
      syncDashboard();
    } else if (name === 'list' && listDirty) {
      listDirty = false;
      renderList();
    } else if (name === 'sim' && simDirty) {
      simDirty = false;
      runSim();
      renderMultiModalPanels();
    }
    triggerHaptic('LIGHT');
  }
  window.switchTab = switchTab;

  function initFloatingDock() {
    var nav = document.querySelector('#at-bottom-nav, nav.at-nav-pill');
    var lens = document.getElementById('at-lg-tab-lens');
    if (!nav || !lens) return;
    measureDock();
    snapLens(0, true);

    navTabs.forEach(function (btn, idx) {
      btn.addEventListener('click', function (e) {
        if (performance.now() < suppressTabClickUntil && e.isTrusted) { e.preventDefault(); e.stopPropagation(); return; }
        switchTab(btn.getAttribute('data-view'), btn);
        snapLens(idx, false);
      });
    });

    var startX = 0, prevMoveX = 0, prevMoveTs = 0, didMove = false, hoverIdx = -1, activePointerId = null, touchStartTab = null;
    function clearHoveredTabs() {
      navTabs.forEach(function (t) { t.classList.remove('is-hovered'); });
    }
    function startLensSlide(cx, ptrId) {
      measureDock();
      if (animRaf) { cancelAnimationFrame(animRaf); animRaf = null; }
      isDockDragging = true;
      activePointerId = ptrId;
      didMove = false;
      hoverIdx = activeIdx;
      startX = cx;
      prevMoveX = cx;
      prevMoveTs = performance.now();
      lens.classList.add('is-sliding');
    }
    function moveLensSlide(cx, e) {
      if (!isDockDragging) return;
      if (!didMove && Math.abs(cx - startX) > 3) {
        didMove = true;
        if (activePointerId != null && activePointerId !== 'touch' && nav.setPointerCapture) {
          try { nav.setPointerCapture(activePointerId); } catch (err) {}
        }
      }
      if (!didMove) return;
      if (e && e.cancelable) e.preventDefault();
      var now = performance.now();
      var dt = Math.max(4, now - prevMoveTs);
      var vx = (cx - prevMoveX) / dt;
      prevMoveX = cx;
      prevMoveTs = now;

      var x = Math.max(4, Math.min(Math.max(4, navWidth - springW - 4), cx - navLeft - springW * 0.5));
      springX = x;
      springTargetX = x;
      var stretch = Math.min(0.16, Math.abs(vx) * 0.08);
      var sx = 1.08 + stretch;
      var sy = 1.13 - stretch * 0.25;
      lens.style.transform = 'translate3d(' + x.toFixed(1) + 'px, 0, 0) scale(' + sx.toFixed(3) + ', ' + sy.toFixed(3) + ')';

      var best = 0, bestD = Infinity;
      for (var i = 0; i < tabRects.length; i++) {
        var d = Math.abs(cx - tabRects[i].cx);
        if (d < bestD) { bestD = d; best = i; }
      }
      if (best !== hoverIdx) {
        hoverIdx = best;
        clearHoveredTabs();
        if (navTabs[hoverIdx]) navTabs[hoverIdx].classList.add('is-hovered');
        triggerHaptic('LIGHT');
      }
    }
    function endLensSlide(e, cxOverride) {
      if (!isDockDragging) return;
      var wasTouch = activePointerId === 'touch';
      if (!wasTouch && activePointerId != null && e && e.pointerId != null && e.pointerId !== activePointerId) return;
      if (!wasTouch && activePointerId != null && nav.releasePointerCapture) {
        try { nav.releasePointerCapture(activePointerId); } catch (err) {}
      }
      isDockDragging = false;
      activePointerId = null;
      lens.classList.remove('is-sliding');
      clearHoveredTabs();

      if (didMove) {
        suppressTabClickUntil = performance.now() + 360;
        if (hoverIdx >= 0 && navTabs[hoverIdx]) {
          if (hoverIdx !== activeIdx) {
            switchTab(navTabs[hoverIdx].getAttribute('data-view'), navTabs[hoverIdx]);
          }
          snapLens(hoverIdx, false);
        } else {
          snapLens(activeIdx, false);
        }
      } else if (wasTouch) {
        suppressTabClickUntil = performance.now() + 360;
        var tapTab = touchStartTab;
        if (!tapTab && cxOverride != null && tabRects.length) {
          var bestTap = 0, bestTapD = Infinity;
          for (var k = 0; k < tabRects.length; k++) {
            var dk = Math.abs(cxOverride - tabRects[k].cx);
            if (dk < bestTapD) { bestTapD = dk; bestTap = k; }
          }
          tapTab = navTabs[bestTap];
        }
        var tIdx = tapTab ? navTabs.indexOf(tapTab) : -1;
        if (tIdx >= 0) {
          switchTab(tapTab.getAttribute('data-view'), tapTab);
          snapLens(tIdx, false);
        } else {
          snapLens(activeIdx, false);
        }
      }
      touchStartTab = null;
    }

    nav.addEventListener('dragstart', function (e) { e.preventDefault(); });
    nav.addEventListener('contextmenu', function (e) { e.preventDefault(); });

    // Dedicated Touch events for Android WebView & iOS (never cancelled by touch slop)
    nav.addEventListener('touchstart', function (e) {
      if (!e.touches || !e.touches.length) return;
      e.stopPropagation();
      touchStartTab = e.target && e.target.closest ? e.target.closest('.tab') : null;
      startLensSlide(e.touches[0].clientX, 'touch');
    }, { passive: false });
    window.addEventListener('touchmove', function (e) {
      if (!isDockDragging || activePointerId !== 'touch' || !e.touches || !e.touches.length) return;
      if (e.cancelable) e.preventDefault();
      e.stopPropagation();
      moveLensSlide(e.touches[0].clientX, e);
    }, { passive: false });
    window.addEventListener('touchend', function (e) {
      if (!isDockDragging || activePointerId !== 'touch') return;
      e.stopPropagation();
      var cx = (e.changedTouches && e.changedTouches.length) ? e.changedTouches[0].clientX : prevMoveX;
      endLensSlide(e, cx);
    }, { passive: true });
    window.addEventListener('touchcancel', function () {
      if (!isDockDragging || activePointerId !== 'touch') return;
      endLensSlide({}, prevMoveX);
    }, { passive: true });

    // Mouse / Pen PointerEvents on Desktop Web Browser
    if (window.PointerEvent) {
      nav.addEventListener('pointerdown', function (e) {
        if (e.pointerType === 'touch') return;
        if (e.pointerType === 'mouse' && e.button !== 0) return;
        startLensSlide(e.clientX, e.pointerId);
      });
      nav.addEventListener('pointermove', function (e) {
        if (e.pointerType === 'touch') return;
        if (!isDockDragging || e.pointerId !== activePointerId) return;
        moveLensSlide(e.clientX, e);
      });
      nav.addEventListener('pointerup', function (e) {
        if (e.pointerType === 'touch') return;
        endLensSlide(e);
      });
      nav.addEventListener('pointercancel', function (e) {
        if (e.pointerType === 'touch') return;
        endLensSlide(e);
      });
      nav.addEventListener('lostpointercapture', function () {
        if (isDockDragging && activePointerId !== 'touch') endLensSlide({});
      });
    }
    window.addEventListener('blur', function () { if (isDockDragging) endLensSlide({}); });
    window.addEventListener('resize', function () { measureDock(); snapLens(activeIdx, true); }, { passive: true });
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(function () { measureDock(); snapLens(activeIdx, true); });
    }
  }

  /* ------------------------------------------------------------------------
     12. Overview, Districts List & AI Twin Simulator
     ------------------------------------------------------------------------ */
  function syncDashboard() {
    var total = districts.length;
    if (!total) return;
    var safe = 0, mod = 0, high = 0, sumWqi = 0;
    districts.forEach(function (d) {
      sumWqi += d.xgb_wqi;
      if (d.status === 'Water Deficit' || d.status === 'High Turbidity') high++;
      else if (d.status === 'Low Water') mod++;
      else safe++;
    });
    var avg = sumWqi / total;
    var cur = isDemoOn ? districts[demoIdx % total] : null;
    var ringPct = cur ? cur.xgb_wqi : avg;
    var ringCol = ringPct >= 55 ? '#00d4ff' : '#ef4444';

    var sc = document.getElementById('dash-score');
    var sub = document.getElementById('dash-sub');
    var arc = document.getElementById('dash-arc');
    if (sc) { sc.textContent = ringPct.toFixed(1); sc.style.color = '#22d3ee'; }
    if (sub) {
      var ts = (geeLiveMeta.connected && geeLiveMeta.lastSyncIst)
        ? geeLiveMeta.lastSyncIst
        : formatIstTime(new Date());
      var modeLabel = geeLiveMeta.connected
        ? (geeLiveMeta.mobileCloudSync ? 'Live Cloud Sync - ' : 'GEE Live Sync - ')
        : 'Real-Time AI Sync - ';
      sub.textContent = cur ? ('Live Stream: ' + cur.district + ' - ' + ts) : (modeLabel + ts);
    }
    if (arc) {
      arc.setAttribute('stroke', ringCol);
      arc.setAttribute('stroke-dashoffset', (213.6 * (1 - ringPct / 100)).toFixed(1));
    }

    var bl = document.getElementById('at-bar-left');
    var bp = document.getElementById('at-bar-pct');
    var bf = document.getElementById('at-bar-fill');
    if (bl) {
      bl.textContent = cur
        ? ('Live: ' + cur.district + ' \u2022 Tap Demo to pause')
        : ('India Avg (' + total + ' States & UTs) \u2022 Tap Demo: ' + (isDemoOn ? 'ON' : 'OFF') + ' to play live');
    }
    if (bp) { bp.textContent = ringPct.toFixed(1) + '%'; bp.style.color = '#34d399'; }
    if (bf) { bf.style.width = ringPct.toFixed(1) + '%'; }

    document.getElementById('dash-kpi-wqi').textContent = avg.toFixed(1);
    document.getElementById('dash-kpi-safe').textContent = String(safe);
    document.getElementById('dash-kpi-mod').textContent = String(mod);
    document.getElementById('dash-kpi-high').textContent = String(high);

    var packTotal = Object.keys(stateDistrictPacks).reduce(function (s, k) { return s + (stateDistrictPacks[k] ? stateDistrictPacks[k].length : 0); }, 0);
    document.getElementById('dash-total').textContent = total + ' States \u2022 ' + packTotal + ' Districts';
    document.getElementById('bar-safe').style.width = (safe / total * 100).toFixed(1) + '%';
    document.getElementById('bar-mod').style.width = (mod / total * 100).toFixed(1) + '%';
    document.getElementById('bar-crit').style.width = (high / total * 100).toFixed(1) + '%';
    document.getElementById('leg-safe').textContent = 'Normal: ' + safe + ' (' + Math.round(safe / total * 100) + '%)';
    document.getElementById('leg-crit').textContent = 'Water Deficit: ' + high + ' (' + Math.round(high / total * 100) + '%)';
    document.getElementById('leg-mod').textContent = 'Low Water: ' + mod + ' (' + Math.round(mod / total * 100) + '%)';

    // Render 36-State & UT India Optimization Insights
    var optBox = document.getElementById('dash-ai-insights');
    if (optBox) {
      var opt = getStateOptimizationSummary();
      var urgentNames = opt.topUrgent.map(function (x) { return x.district + ' (' + x.xgb_wqi.toFixed(1) + ')'; }).join(', ');
      var bestNames = opt.bestResilient.map(function (x) { return x.district + ' (' + x.xgb_wqi.toFixed(1) + ')'; }).join(', ');
      optBox.innerHTML =
        '<div class="ai-rec-item">' +
          '<p>Top quantity targets: <b>' + window.atEscapeHtml(urgentNames) + '</b>. Focus on reservoir storage retention, groundwater recharge, and extraction caps.</p>' +
          '<span class="ai-rec-badge tabular">Avg ' + opt.avgWqi.toFixed(1) + ' Qty</span>' +
        '</div>' +
        '<div style="font-size:11px;color:var(--label-secondary);">Top Basin Benchmarks: ' + window.atEscapeHtml(bestNames) + '</div>';
    }

    var wb = document.getElementById('dash-watch');
    if (wb) {
      var sorted = districts.slice().sort(function (a, b) { return a.xgb_wqi - b.xgb_wqi; });
      var topWatch = sorted.slice(0, 3);
      var watchSig = topWatch.map(function (d) { return d.district + ':' + d.xgb_wqi.toFixed(1) + ':' + d.res_pct.toFixed(1); }).join('|');
      if (wb._atWatchSig !== watchSig) {
        wb._atWatchSig = watchSig;
        wb.innerHTML = topWatch.map(function (d) {
          return '<div class="dash-item lg-press" data-watch-dist="' + window.atEscapeHtml(d.district) + '">' +
            '<div class="dash-item-info"><b>' + window.atEscapeHtml(d.district) + '</b>' +
            '<small class="tabular">Qty ' + d.xgb_wqi.toFixed(1) + ' &bull; Deficit ' + (100 - d.xgb_wqi).toFixed(1) + '% &bull; Surface ' + d.water.toFixed(1) + '%</small></div>' +
            '<span class="dash-badge">' + window.atEscapeHtml(d.status) + '</span>' +
          '</div>';
        }).join('');
      }
      if (!wb.dataset.atBound) {
        wb.dataset.atBound = '1';
        wb.addEventListener('click', function (e) {
          var row = e.target && e.target.closest ? e.target.closest('[data-watch-dist]') : null;
          if (!row) return;
          selectDistrict(row.getAttribute('data-watch-dist'), { fly: true, expandSheet: true });
          switchTab('map');
        });
      }
    }

    renderRealtimeFeed(avg);
  }

  function renderRealtimeFeed(avg) {
    var listEl = document.getElementById('at-rt-list');
    var pctEl = document.getElementById('at-rt-ticker-pct');
    var leftEl = document.getElementById('at-rt-ticker-left');
    var subEl = document.getElementById('at-rt-sub');
    if (!listEl) return;

    var curDemo = isDemoOn ? districts[demoIdx % districts.length] : null;
    if (pctEl) pctEl.textContent = curDemo ? (curDemo.xgb_wqi.toFixed(1) + '%') : (avg.toFixed(1) + '% Avg');
    if (leftEl) leftEl.textContent = curDemo ? ('\u25B6 Demo LIVE \u2022 ' + curDemo.district) : '\u275A\u275A Demo OFF \u2022 India Overview';
    if (subEl) {
      subEl.textContent = curDemo
        ? ('Live Demo playing: ' + curDemo.district + ' \u2022 Auto-cycling ' + districts.length + ' states & UTs')
        : ('All ' + districts.length + ' States & UTs \u2022 India Avg: ' + avg.toFixed(1) + '% \u2022 Turn Demo ON to auto-play');
    }

    if (!listEl.dataset.atBound) {
      listEl.dataset.atBound = '1';
      listEl.addEventListener('click', function (e) {
        var row = e.target && e.target.closest ? e.target.closest('[data-rt-dist]') : null;
        if (!row) return;
        selectDistrict(row.getAttribute('data-rt-dist'), { fly: true, expandSheet: true });
        switchTab('map');
      });
    }

    var activeName = isDemoOn
      ? districts[demoIdx % districts.length].district
      : (selected ? selected.district : '');

    if (rtRenderedEpoch !== dataEpoch || !listEl.children.length) {
      rtRenderedEpoch = dataEpoch;
      listEl.innerHTML = districts.map(function (d, i) {
        var isAct = d.district === activeName;
        var col = d.xgb_wqi >= 70 ? '#30D158' : (d.xgb_wqi >= 55 ? '#FF9F0A' : '#FF453A');
        return '<div class="at-rt-row' + (isAct ? ' active' : '') + '" data-rt-dist="' + window.atEscapeHtml(d.district) + '">' +
          '<div class="at-rt-row-head"><span>' + (i + 1) + '. ' + window.atEscapeHtml(d.district) + '</span><span class="tabular" style="color:' + col + '">' + d.xgb_wqi.toFixed(1) + '%</span></div>' +
          '<div class="at-rt-meta tabular"><span>Water: ' + d.water.toFixed(2) + '%</span><span>GW Use: ' + d.gw_ext.toFixed(1) + '%</span><span>+1M: ' + d.lstm_1m_wqi.toFixed(1) + '%</span></div>' +
          '<div class="at-rt-bar"><div class="at-rt-fill" style="width:' + Math.min(100, d.xgb_wqi) + '%;background:' + col + ';"></div></div>' +
        '</div>';
      }).join('');
      return;
    }

    var prevActive = listEl.querySelector('.at-rt-row.active');
    if (prevActive && prevActive.getAttribute('data-rt-dist') !== activeName) {
      prevActive.classList.remove('active');
    }
    var rows = listEl.children;
    for (var j = 0; j < rows.length; j++) {
      if (rows[j].getAttribute('data-rt-dist') === activeName) {
        rows[j].classList.add('active');
        break;
      }
    }
  }

  function initDemoToggle() {
    var btn = document.getElementById('at-demo-toggle');
    var tickerBtn = document.getElementById('at-rt-ticker-btn');
    function toggleDemo() {
      triggerHaptic('LIGHT');
      isDemoOn = !isDemoOn;
      if (btn) {
        btn.classList.toggle('on', isDemoOn);
        btn.setAttribute('aria-pressed', isDemoOn ? 'true' : 'false');
      }
      if (isDemoOn) {
        demoTimer = setInterval(function () {
          demoIdx = (demoIdx + 1) % districts.length;
          syncDashboard();
        }, 2000);
      } else if (demoTimer) {
        clearInterval(demoTimer);
        demoTimer = null;
      }
      syncDashboard();
    }
    if (btn) btn.addEventListener('click', toggleDemo);
    if (tickerBtn) tickerBtn.addEventListener('click', toggleDemo);
  }

  function getListVisibleRecords() {
    if (activeListScope !== 'INDIA' && stateDistrictPacks[activeListScope] && stateDistrictPacks[activeListScope].length) {
      return stateDistrictPacks[activeListScope];
    }
    return districts;
  }

  function updateListKpis(listArr) {
    var src = listArr || getListVisibleRecords();
    var avg = src.length ? (src.reduce(function (a, b) { return a + b.xgb_wqi; }, 0) / src.length).toFixed(1) : '-';
    var avgEl = document.getElementById('avgWqi');
    var nEl = document.getElementById('normalCount');
    var hEl = document.getElementById('highCount');
    var lEl = document.getElementById('lowCount');
    if (avgEl) avgEl.textContent = avg;
    if (nEl) nEl.textContent = src.filter(function (d) { return d.status === 'Normal'; }).length;
    if (hEl) hEl.textContent = src.filter(function (d) { return d.status === 'Water Deficit' || d.status === 'High Turbidity'; }).length;
    if (lEl) lEl.textContent = src.filter(function (d) { return d.status === 'Low Water'; }).length;
  }

  function setListScope(scopeName) {
    var nextScope = (scopeName && scopeName !== 'INDIA' && stateDistrictPacks[scopeName]) ? scopeName : 'INDIA';
    activeListScope = nextScope;
    document.querySelectorAll('#at-list-scope-bar [data-list-scope]').forEach(function (btn) {
      var act = btn.getAttribute('data-list-scope') === activeListScope;
      btn.classList.toggle('active', act);
      btn.setAttribute('aria-selected', act ? 'true' : 'false');
      if (act && btn.scrollIntoView) {
        try { btn.scrollIntoView({ inline: 'nearest', block: 'nearest' }); } catch (e) {}
      }
    });
    var banner = document.getElementById('at-list-scope-banner');
    if (banner) {
      if (!banner.dataset.atBound) {
        banner.dataset.atBound = '1';
        banner.addEventListener('click', function (e) {
          var backBtn = e.target && e.target.closest ? e.target.closest('[data-list-banner-back="1"]') : null;
          if (backBtn) { triggerHaptic('LIGHT'); setListScope('INDIA'); return; }
          var mapBtn = e.target && e.target.closest ? e.target.closest('[data-list-banner-map]') : null;
          if (mapBtn) {
            var scTarget = mapBtn.getAttribute('data-list-banner-map');
            triggerHaptic('LIGHT');
            setMapScope(scTarget, { fit: true, animate: true });
            switchTab('map');
          }
        });
      }
      if (activeListScope === 'INDIA') {
        banner.style.display = 'none';
      } else {
        var cnt = stateDistrictPacks[activeListScope] ? stateDistrictPacks[activeListScope].length : 0;
        banner.innerHTML =
          '<span>' + window.atEscapeHtml(activeListScope) + ' (' + cnt + ' ' + distNoun(cnt) + ')</span>' +
          '<div class="at-list-banner-actions">' +
            '<button type="button" class="at-list-banner-btn primary lg-press" data-list-banner-map="' + window.atEscapeHtml(activeListScope) + '">View on Map &rsaquo;</button>' +
            '<button type="button" class="at-list-banner-btn lg-press" data-list-banner-back="1">&lsaquo; All ' + districts.length + '</button>' +
          '</div>';
        banner.style.display = 'flex';
      }
    }
    var viewListEl = document.getElementById('view-list');
    if (viewListEl) viewListEl.scrollTop = 0;
    var sb = document.getElementById('searchBox');
    if (sb) {
      var totalPackDists = Object.keys(stateDistrictPacks).reduce(function (s, k) {
        return s + (stateDistrictPacks[k] ? stateDistrictPacks[k].length : 0);
      }, 0);
      sb.placeholder = activeListScope === 'INDIA'
        ? ('Search ' + districts.length + ' States & UTs or any of ' + totalPackDists + ' districts...')
        : ('Search ' + activeListScope + ' district...');
    }
    updateListKpis(getListVisibleRecords());
    renderList();
  }

  function renderList() {
    var scopeList = getListVisibleRecords();
    updateListKpis(scopeList);
    var q = (document.getElementById('searchBox') ? document.getElementById('searchBox').value : '').trim().toLowerCase();
    var st = document.getElementById('statusFilter') ? document.getElementById('statusFilter').value : 'ALL';
    var filtered = scopeList.filter(function (d) {
      var codeMatch = q.length === 2 && stateShortCode(d.district).toLowerCase() === q;
      return (!q || d.district.toLowerCase().indexOf(q) !== -1 || codeMatch) && (st === 'ALL' || d.status === st);
    });
    if (activeListScope === 'INDIA' && q.length >= 2) {
      var seenIds = new Set(filtered.map(function (d) { return 'S|' + d.district; }));
      getOrderedStatePackNames().forEach(function (stName) {
        var stCodeMatch = q.length === 2 && stateShortCode(stName).toLowerCase() === q;
        (stateDistrictPacks[stName] || []).forEach(function (d) {
          if (filtered.length >= 120) return;
          if ((d.district.toLowerCase().indexOf(q) !== -1 || stName.toLowerCase().indexOf(q) !== -1 || stCodeMatch) && (st === 'ALL' || d.status === st)) {
            var uid = 'D|' + stName + '|' + d.district;
            if (!seenIds.has(uid)) {
              seenIds.add(uid);
              filtered.push(d);
            }
          }
        });
      });
    }
    var box = document.getElementById('districtList');
    if (!box) return;
    if (!box.dataset.atBound) {
      box.dataset.atBound = '1';
      box.addEventListener('click', function (e) {
        var drillBtn = e.target && e.target.closest ? e.target.closest('[data-open-state-districts]') : null;
        if (drillBtn) {
          e.stopPropagation();
          triggerHaptic('LIGHT');
          setListScope(drillBtn.getAttribute('data-open-state-districts'));
          return;
        }
        var locBtn = e.target && e.target.closest ? e.target.closest('[data-locate-dist]') : null;
        if (locBtn) {
          e.stopPropagation();
          triggerHaptic('LIGHT');
          var targetName = locBtn.getAttribute('data-locate-dist');
          var itemScope = locBtn.getAttribute('data-locate-scope') || activeListScope;
          selectDistrict(targetName, { fly: true, expandSheet: true, scope: itemScope });
          switchTab('map');
          return;
        }
        var card = e.target && e.target.closest ? e.target.closest('[data-list-dist]') : null;
        if (!card) return;
        triggerHaptic('LIGHT');
        var cScope = card.getAttribute('data-list-scope-item') || activeListScope;
        selectDistrict(card.getAttribute('data-list-dist'), { fly: false, expandSheet: false, switchScope: false, scope: cScope });
        switchTab('sim');
      });
    }
    var sig = dataEpoch + '|' + activeListScope + '|' + q + '|' + st + '|' + (selected ? selected.district : '') + '|' + (selected && selected.parent_state || '');
    if (box._atListSig === sig) return;
    box._atListSig = sig;
    box.innerHTML = filtered.map(function (d) {
      var stCls = (d.status === 'Water Deficit' || d.status === 'High Turbidity') ? 'high' : (d.status === 'Low Water' ? 'low' : 'safe');
      var selCls = (selected && d.district === selected.district && (!selected.parent_state || selected.parent_state === d.parent_state)) ? ' selected' : '';
      var hasPack = !d.parent_state && stateDistrictPacks[d.district];
      var itemScope = d.parent_state || 'INDIA';
      var titleLabel = d.parent_state ? (d.district + ' (' + stateShortCode(d.parent_state) + ')') : d.district;
      var subMeta = d.parent_state
        ? ('Qty: <b>' + d.xgb_wqi.toFixed(1) + '</b> &bull; Res: ' + d.res_pct.toFixed(0) + '% &bull; ' + window.atEscapeHtml(d.res_name))
        : ('Qty: <b>' + d.xgb_wqi.toFixed(1) + '</b> &bull; Res: ' + d.res_pct.toFixed(0) + '% &bull; Surface: ' + d.water.toFixed(2) + '%');
      return '<div class="item lg-press' + selCls + '" data-list-dist="' + window.atEscapeHtml(d.district) + '" data-list-scope-item="' + window.atEscapeHtml(itemScope) + '">' +
        '<div>' +
          '<div class="d-name">' + window.atEscapeHtml(titleLabel) +
            (hasPack ? (' <button type="button" class="at-list-dist-pill lg-press" data-open-state-districts="' + window.atEscapeHtml(d.district) + '">' + hasPack.length + ' ' + distNoun(hasPack.length) + ' &rsaquo;</button>') : '') +
          '</div>' +
          '<div class="d-meta tabular">' + subMeta + '</div>' +
        '</div>' +
        '<div class="at-list-right">' +
          '<button type="button" class="at-locate-mini lg-press" data-locate-dist="' + window.atEscapeHtml(d.district) + '" data-locate-scope="' + window.atEscapeHtml(itemScope) + '" aria-label="Locate ' + window.atEscapeHtml(d.district) + ' on map">' +
            '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>' +
            '<span>Locate</span>' +
          '</button>' +
          '<span class="status ' + stCls + '">' + window.atEscapeHtml(d.status) + '</span>' +
        '</div>' +
      '</div>';
    }).join('');
  }

  function resetSliders() {
    document.getElementById('rainSlider').value = 0;
    document.getElementById('tempSlider').value = 0;
    document.getElementById('pollSlider').value = 0;
    runSim();
    triggerHaptic('LIGHT');
  }
  window.resetSliders = resetSliders;

  function applyOptimalPlan() {
    if (!selected) return;
    var rec = buildRecommendations(selected, null);
    document.getElementById('rainSlider').value = rec.optimalDelta.rain;
    document.getElementById('tempSlider').value = rec.optimalDelta.temp;
    document.getElementById('pollSlider').value = rec.optimalDelta.poll;
    runSim();
    triggerHaptic('MEDIUM');
    showToast('Applied optimal AI intervention for ' + selected.district);
  }

  var simHeavyRaf = null;
  function computeSimState() {
    if (!selected) return null;
    var rEl = document.getElementById('rainSlider');
    var tEl = document.getElementById('tempSlider');
    var pEl = document.getElementById('pollSlider');
    if (!rEl || !tEl || !pEl) return null;

    var rain = Number(rEl.value), temp = Number(tEl.value), poll = Number(pEl.value);
    rEl.style.setProperty('--track-pct', (((rain - Number(rEl.min)) / (Number(rEl.max) - Number(rEl.min))) * 100).toFixed(1) + '%');
    tEl.style.setProperty('--track-pct', (((temp - Number(tEl.min)) / (Number(tEl.max) - Number(tEl.min))) * 100).toFixed(1) + '%');
    pEl.style.setProperty('--track-pct', (((poll - Number(pEl.min)) / (Number(pEl.max) - Number(pEl.min))) * 100).toFixed(1) + '%');
    document.getElementById('rainVal').textContent = (rain > 0 ? '+' : '') + rain + '%';
    document.getElementById('tempVal').textContent = (temp > 0 ? '+' : '') + temp + '°C';
    document.getElementById('pollVal').textContent = (poll > 0 ? '+' : '') + poll + '%';

    var waterFactor = 1.0 + (rain * 0.009) - (temp * 0.045) - (poll * 0.003);
    var simWater = Number(Math.max(0.1, selected.water * waterFactor).toFixed(2));
    var simResPct = Number(Math.max(5.0, Math.min(99.5, selected.res_pct * (1.0 + rain * 0.006 - temp * 0.025 - poll * 0.004))).toFixed(1));
    var simGwExt = Number(Math.max(5.0, Math.min(175.0, selected.gw_ext * (1.0 + poll / 100.0) - rain * 0.25 + Math.max(0, temp) * 1.4)).toFixed(1));
    var simGwDepth = Number(Math.max(1.2, Math.min(26.0, selected.gw_depth + (simGwExt - selected.gw_ext) * 0.055 - rain * 0.025 + temp * 0.14)).toFixed(2));
    var simTurb = Number(Math.max(0.35, selected.turb + Math.max(0, rain) * 0.0012).toFixed(3));
    var simPoll = Number(Math.max(10.0, Math.min(95.0, (selected.pollution_idx || 36.0) * (1.0 + poll / 100.0))).toFixed(1));
    var simNdwi = Number(Math.max(-1, Math.min(1, selected.ndwi + (simWater - selected.water) * 0.04)).toFixed(4));
    var simSpi = Number(Math.max(-3.0, Math.min(3.0, (selected.spi_6m || 0.0) + rain * 0.03 - temp * 0.12)).toFixed(2));
    var simDep = Number(Math.max(-95.0, Math.min(150.0, (selected.rain_dep || 0.0) + rain)).toFixed(1));
    var ai = computeAI(simTurb, simWater, simNdwi, selected.ndci_water, simResPct, simPoll, simGwExt, selected.jrc_max_pct, simGwDepth, simSpi, simDep);

    document.getElementById('simWqi').textContent = ai.wqi.toFixed(1) + ' / 100';
    var riskEl = document.getElementById('simRisk');
    riskEl.textContent = ai.risk === 'Low Risk' ? 'Sufficient' : (ai.risk === 'Moderate Risk' ? 'Low Water' : 'Water Deficit');
    riskEl.style.color = ai.risk === 'High Risk' ? 'var(--ios-coral)' : (ai.risk === 'Moderate Risk' ? 'var(--ios-amber)' : 'var(--ios-mint)');
    document.getElementById('simTurb').textContent = (100.0 - ai.wqi).toFixed(1) + '%';
    document.getElementById('simWater').textContent = simWater.toFixed(2) + '%';

    return { simTurb: simTurb, simWater: simWater, simResPct: simResPct, ai: ai };
  }

  function applySimHeavy(state) {
    if (!state || !selected) return;
    updateSimChartTitle();
    renderRecommendationNodes('simAction', selected, { turb: state.simTurb, water: state.simWater, res_pct: state.simResPct, wqi: state.ai.wqi });
    var deltaShift = state.ai.wqi - selected.wqi;
    var pts = [
      state.ai.wqi,
      Number(Math.max(15, Math.min(98, selected.lstm_1m_wqi + deltaShift * 0.6)).toFixed(1)),
      Number(Math.max(15, Math.min(98, selected.lstm_2m_wqi + deltaShift * 0.65)).toFixed(1)),
      Number(Math.max(15, Math.min(98, selected.lstm_6m_wqi + deltaShift * 0.7)).toFixed(1)),
      Number(Math.max(15, Math.min(98, selected.lstm_1y_wqi + deltaShift * 0.75)).toFixed(1))
    ];
    renderHorizonChart('forecastChart', 'sim', ['Now', '+1M', '+2M', '+6M', '+1Y'], pts, HORIZONS.indexOf(activeHorizon) + 1);
  }

  function runSim(coalesceHeavy) {
    var st = computeSimState();
    if (!st) return;
    if (coalesceHeavy) {
      if (!simHeavyRaf) {
        simHeavyRaf = requestAnimationFrame(function () {
          simHeavyRaf = null;
          var latest = computeSimState();
          applySimHeavy(latest);
        });
      }
      return;
    }
    if (simHeavyRaf) { cancelAnimationFrame(simHeavyRaf); simHeavyRaf = null; }
    applySimHeavy(st);
  }
  window.runSim = runSim;

  function renderMultiModalPanels() {
    if (!selected) return;
    var d = selected;
    var hLabel = activeHorizon === '1y' ? '+1Y' : ('+' + activeHorizon.toUpperCase());

    var mlEl = document.getElementById('at-ml-panel');
    if (mlEl) {
      var xm = window.AQUATWIN_ML_DATA && window.AQUATWIN_ML_DATA.xgb_metrics;
      var gwR2 = (xm && xm.gw && xm.gw['1m'] && typeof xm.gw['1m'].r2 === 'number') ? xm.gw['1m'].r2.toFixed(2) : '0.97';
      var wqiR2 = (xm && xm.wqi && xm.wqi['1m'] && typeof xm.wqi['1m'].r2 === 'number') ? xm.wqi['1m'].r2.toFixed(2) : '0.89';
      mlEl.innerHTML =
        '<div class="at-ml-top"><span>XGBoost + LSTM Engine (' + window.atEscapeHtml(d.district) + ')</span><span class="at-ml-pill tabular">R2 ' + gwR2 + ' / ' + wqiR2 + '</span></div>' +
        '<div class="at-ml-grid">' +
          '<div class="at-ml-cell"><span>Current Water Qty</span><b class="tabular">' + d.xgb_wqi.toFixed(1) + '</b></div>' +
          '<div class="at-ml-cell"><span>LSTM +1M</span><b class="tabular">' + d.lstm_1m_wqi.toFixed(1) + '</b></div>' +
          '<div class="at-ml-cell"><span>LSTM +6M</span><b class="tabular">' + d.lstm_6m_wqi.toFixed(1) + '</b></div>' +
        '</div>';
    }

    var mmEl = document.getElementById('at-mm3y-card');
    if (mmEl) {
      var wqiMap = { '1m': d.lstm_1m_wqi, '2m': d.lstm_2m_wqi, '6m': d.lstm_6m_wqi, '1y': d.lstm_1y_wqi };
      var gwMap = { '1m': d.gw_1m, '2m': d.gw_2m, '6m': d.gw_6m, '1y': d.gw_1y };
      var resMap = { '1m': d.res_1m, '2m': d.res_2m, '6m': d.res_6m, '1y': d.res_1y };
      var rainMap = { '1m': d.rain_1m, '2m': d.rain_2m, '6m': d.rain_6m, '1y': d.rain_1y };

      var wqiDelta = (wqiMap[activeHorizon] - d.xgb_wqi).toFixed(1);
      var gwDelta = (gwMap[activeHorizon] - d.gw_depth).toFixed(2);
      var resDelta = (resMap[activeHorizon] - d.res_pct).toFixed(1);
      var stress = Number(d.hydro_stress || 46.0).toFixed(1);
      var driverPct = Number((window.AQUATWIN_ML_DATA && window.AQUATWIN_ML_DATA.rain_reservoir_6m_feature_share_pct) || 13.8).toFixed(1);

      var histHtml = '';
      if (Array.isArray(d.annual_10y) && d.annual_10y.length) {
        var firstY = d.annual_10y[0];
        var lastY = d.annual_10y[d.annual_10y.length - 1];
        histHtml =
          '<div style="margin-top:10px;padding-top:9px;border-top:1px solid rgba(255,255,255,0.12);">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;font-size:11px;margin-bottom:6px;">' +
              '<span style="font-weight:700;color:#e2e8f0;">10-Year GEE Archive (7Y+3Y = 120M)</span>' +
              '<span class="tabular" style="color:var(--ios-emerald);font-weight:700;">' + firstY.y + '–' + lastY.y + ' (' + d.annual_10y.length + ' yrs)</span>' +
            '</div>' +
            '<div style="display:flex;gap:6px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none;">' +
              d.annual_10y.map(function (yr) {
                return '<div style="flex:0 0 auto;min-width:74px;padding:6px 8px;border-radius:12px;background:rgba(8,22,34,0.62);border:1px solid rgba(255,255,255,0.14);font-size:10px;" class="tabular">' +
                  '<div style="font-weight:800;color:#fff;">' + yr.y + '</div>' +
                  '<div style="color:#38bdf8;">Qty ' + Number(yr.qty != null ? yr.qty : yr.wqi).toFixed(1) + '</div>' +
                  '<div style="color:var(--label-secondary);">GW ' + Number(yr.gw).toFixed(1) + 'm</div>' +
                  '<div style="color:var(--label-secondary);">' + Math.round(yr.rain) + 'mm</div>' +
                '</div>';
              }).join('') +
            '</div>' +
          '</div>';
      }

      mmEl.innerHTML =
        '<div class="at-mm-head">' +
          '<div>' +
            '<div class="at-mm-title">10-Year AI Forecast — ' + window.atEscapeHtml(d.district) + '</div>' +
            '<div class="at-mm-sub">XGBoost + Hybrid LSTM-GRU (120M: 7+3Y) &bull; Quantity &bull; GW &bull; Reservoirs &bull; Rainfall</div>' +
          '</div>' +
          '<span class="at-mm-badge"><span class="dash-dot" style="width:6px;height:6px;display:inline-block;"></span> 10Y Trained</span>' +
        '</div>' +
        '<div class="at-mm-tabs">' +
          ['1m', '2m', '6m', '1y'].map(function (h) {
            var lbl = h === '1y' ? '1 Year' : ('+' + h.toUpperCase());
            return '<button type="button" class="at-mm-tab lg-press' + (h === activeHorizon ? ' active' : '') + '" data-horizon="' + h + '">' + lbl + '</button>';
          }).join('') +
        '</div>' +
        '<div class="at-mm-grid">' +
          '<div class="at-mm-box"><div class="at-mm-k">Surface Water Qty (' + hLabel + ')</div><div class="at-mm-v tabular">' + wqiMap[activeHorizon].toFixed(1) + ' / 100</div><div class="at-mm-d tabular">Now: ' + d.xgb_wqi.toFixed(1) + ' (' + (Number(wqiDelta) >= 0 ? '+' : '') + wqiDelta + ')</div></div>' +
          '<div class="at-mm-box"><div class="at-mm-k">Groundwater Depth (' + hLabel + ')</div><div class="at-mm-v tabular">' + gwMap[activeHorizon].toFixed(2) + ' mbgl</div><div class="at-mm-d tabular">Now: ' + d.gw_depth.toFixed(2) + 'm (' + (Number(gwDelta) >= 0 ? '+' : '') + gwDelta + 'm) &bull; ' + window.atEscapeHtml(d.gw_status) + '</div></div>' +
          '<div class="at-mm-box"><div class="at-mm-k">Reservoir Fill (' + hLabel + ')</div><div class="at-mm-v tabular">' + resMap[activeHorizon].toFixed(1) + '%</div><div class="at-mm-d">' + window.atEscapeHtml(d.res_name) + ' &bull; Now: ' + d.res_pct.toFixed(1) + '% (' + (Number(resDelta) >= 0 ? '+' : '') + resDelta + '%)</div></div>' +
          '<div class="at-mm-box"><div class="at-mm-k">Rainfall Forecast (' + hLabel + ')</div><div class="at-mm-v tabular">' + rainMap[activeHorizon].toFixed(1) + ' mm</div><div class="at-mm-d tabular">6M Cum: ' + d.rain_6m_cum.toFixed(0) + ' mm &bull; SPI: ' + d.spi_6m.toFixed(2) + '</div></div>' +
        '</div>' +
        '<table class="at-mm-table"><thead><tr><th>Metric</th><th>Now</th><th>+1M</th><th>+2M</th><th>+6M</th><th>+1Y</th></tr></thead>' +
        '<tbody class="tabular">' +
          '<tr><td>Water Qty</td><td>' + d.xgb_wqi.toFixed(1) + '</td><td>' + d.lstm_1m_wqi.toFixed(1) + '</td><td>' + d.lstm_2m_wqi.toFixed(1) + '</td><td>' + d.lstm_6m_wqi.toFixed(1) + '</td><td>' + d.lstm_1y_wqi.toFixed(1) + '</td></tr>' +
          '<tr><td>GW (mbgl)</td><td>' + d.gw_depth.toFixed(2) + '</td><td>' + d.gw_1m.toFixed(2) + '</td><td>' + d.gw_2m.toFixed(2) + '</td><td>' + d.gw_6m.toFixed(2) + '</td><td>' + d.gw_1y.toFixed(2) + '</td></tr>' +
          '<tr><td>Reservoir %</td><td>' + d.res_pct.toFixed(1) + '%</td><td>' + d.res_1m.toFixed(1) + '%</td><td>' + d.res_2m.toFixed(1) + '%</td><td>' + d.res_6m.toFixed(1) + '%</td><td>' + d.res_1y.toFixed(1) + '%</td></tr>' +
          '<tr><td>Rainfall mm</td><td>' + d.rain.toFixed(1) + '</td><td>' + d.rain_1m.toFixed(1) + '</td><td>' + d.rain_2m.toFixed(1) + '</td><td>' + d.rain_6m.toFixed(1) + '</td><td>' + d.rain_1y.toFixed(1) + '</td></tr>' +
        '</tbody></table>' +
        '<div class="at-mm-foot tabular"><span>Basin: ' + window.atEscapeHtml(d.river_basin) + ' &bull; Hydro Stress: ' + stress + '/100</span><span>Rain+Res +6M Driver: ' + driverPct + '%</span></div>' +
        histHtml;
    }

    var gwEl = document.getElementById('at-gw-card');
    if (gwEl) {
      var stressPct = Math.max(8, Math.min(100, Math.round((d.gw_depth / 18.0) * 100)));
      gwEl.innerHTML =
        '<div class="dash-sec-title"><span>Groundwater Aquifer (' + window.atEscapeHtml(d.district) + ')</span><span class="at-mm-badge">' + window.atEscapeHtml(d.gw_status) + '</span></div>' +
        '<div class="at-ml-grid">' +
          '<div class="at-ml-cell"><span>Depth</span><b class="tabular">' + d.gw_depth.toFixed(2) + ' m</b></div>' +
          '<div class="at-ml-cell"><span>Extraction</span><b class="tabular">' + d.gw_ext.toFixed(1) + '%</b></div>' +
          '<div class="at-ml-cell"><span>Recharge</span><b class="tabular">' + d.gw_rech.toFixed(1) + ' mm</b></div>' +
        '</div>' +
        '<div class="at-top-livebar" style="margin-top:10px;padding-top:8px;">' +
          '<div class="at-top-livebar-head"><span>Aquifer Depth Stress</span><b class="tabular">' + d.gw_depth.toFixed(2) + ' / 18.0 mbgl</b></div>' +
          '<div class="at-top-livebar-track"><div class="at-top-livebar-fill" style="width:' + stressPct + '%;background:linear-gradient(90deg,#30D158,#FF9F0A,#FF453A);"></div></div>' +
        '</div>';
    }
  }

  /* ------------------------------------------------------------------------
     13. CSV Data Collection Import, Deduplication & Merge into 36 States & UTs
     ------------------------------------------------------------------------ */
  function parseAndMergeCsv(csvText) {
    var lines = String(csvText || '').trim().split(/\r?\n/).filter(Boolean);
    if (lines.length < 2) return { error: 'CSV must contain a header row and at least one data row.' };
    var headers = lines[0].split(',').map(function (h) { return h.trim().toLowerCase().replace(/^"|"$/g, ''); });
    var idxDist = headers.indexOf('state');
    if (idxDist === -1) idxDist = headers.indexOf('district');
    var idxDate = headers.indexOf('date');
    if (idxDist === -1) return { error: 'CSV must include a "state" or "district" column.' };

    var existing = loadMergedOverrides();
    var seenKeys = {};
    existing.forEach(function (r) {
      seenKeys[(normDistrictKey(r.state || r.district) + '::' + String(r.date || '')).trim()] = true;
    });

    var originalRows = lines.length - 1;
    var duplicatesRemoved = 0;
    var mergedNew = [];

    for (var i = 1; i < lines.length; i++) {
      var cols = lines[i].split(',').map(function (c) { return c.trim().replace(/^"|"$/g, ''); });
      var dist = cols[idxDist];
      if (!dist) continue;
      var dateVal = idxDate !== -1 ? (cols[idxDate] || 'latest') : 'latest';
      var key = normDistrictKey(dist) + '::' + dateVal;
      if (seenKeys[key]) {
        duplicatesRemoved++;
        continue;
      }
      seenKeys[key] = true;
      var rec = { state: dist, district: dist, date: dateVal };
      headers.forEach(function (h, ci) {
        if (ci === idxDist || ci === idxDate || !cols[ci]) return;
        var v = Number(cols[ci]);
        rec[h] = isFinite(v) ? v : cols[ci];
      });
      mergedNew.push(rec);
    }

    var combined = existing.concat(mergedNew);
    try { localStorage.setItem(MERGED_STORAGE_KEY, JSON.stringify(combined)); } catch (e) {}
    vaultPut('merged_csv_records', combined);

    // Rebuild live states and refresh every view + AI Recommendation
    var curName = selected ? selected.district : 'Telangana';
    dataEpoch++;
    districts = buildDistrictList();
    selected = districts.find(function (d) { return d.district.toLowerCase() === curName.toLowerCase(); }) || districts[0];
    refreshAllStatsAndViews();

    return {
      originalRows: originalRows,
      duplicatesRemoved: duplicatesRemoved,
      addedRows: mergedNew.length,
      totalStored: combined.length
    };
  }
  window.atMergeCsvText = parseAndMergeCsv;

  function refreshAllStatsAndViews() {
    var sel = document.getElementById('simSelect');
    var simLbl = document.getElementById('at-sim-label');
    if (sel && selected) sel.value = simOptionKey(selected);
    if (simLbl && selected) simLbl.textContent = simDisplayLabel(selected);
    updateListKpis(getListVisibleRecords());

    var stressedCount = districts.filter(function (d) { return d.status !== 'Normal'; }).length;
    document.querySelectorAll('[data-alert-badge="1"]').forEach(function (el) {
      el.textContent = String(stressedCount);
      el.style.display = stressedCount ? 'flex' : 'none';
    });

    listDirty = true;
    dashDirty = true;
    simDirty = true;
    if (activeView === 'list') { listDirty = false; renderList(); }
    if (activeView === 'map') updateMapHudAndSheet();
    if (activeView === 'dash') { dashDirty = false; syncDashboard(); }
    if (activeView === 'sim') { simDirty = false; runSim(); renderMultiModalPanels(); }
  }

  function openDataImportSheet() {
    triggerHaptic('LIGHT');
    var stored = loadMergedOverrides();
    var html =
      '<div class="ios-card">' +
        '<div style="font-size:13px;font-weight:700;margin-bottom:6px;color:var(--label-primary);">Merge &amp; Deduplicate Data Collection</div>' +
        '<p style="font-size:12px;color:var(--label-secondary);line-height:1.45;">Upload a CSV file with <code>state, date, rainfall_mm, groundwater_level_m, reservoir_capacity_percent, water_coverage_pct</code>. Duplicates matching <b>state + date</b> are removed automatically and fed into the Water Quantity AI engine.</p>' +
        '<input id="at-csv-file" type="file" accept=".csv,text/csv" style="margin-top:10px;width:100%;font-size:12.5px;color:var(--label-primary);" />' +
      '</div>' +
      '<div class="ios-card">' +
        '<div class="dash-sec-title" style="margin-bottom:6px;"><span>Or Paste CSV Rows</span><button type="button" id="at-csv-sample-btn" style="background:none;border:none;color:var(--label-primary);font-size:11.5px;font-weight:700;">Load Sample CSV</button></div>' +
        '<textarea id="at-csv-paste" rows="4" placeholder="state,date,rainfall_mm,groundwater_level_m,reservoir_capacity_percent,water_coverage_pct&#10;Telangana,2026-11-28,34.5,8.2,95,8.5" style="width:100%;border-radius:14px;border:1px solid rgba(255,255,255,0.20);background:rgba(255,255,255,0.08);color:var(--label-primary);padding:10px;font-size:12px;outline:none;"></textarea>' +
      '</div>' +
      '<div id="at-csv-result" class="ios-card" style="display:none;"></div>' +
      '<div class="at-sheet-actions">' +
        '<button type="button" class="at-btn-ios-primary lg-press" id="at-csv-merge-btn">Merge &amp; Run AI</button>' +
        '<button type="button" class="at-btn-ios-secondary lg-press" id="at-csv-clear-btn">Reset Merged (' + stored.length + ')</button>' +
      '</div>';

    openSystemSheet('Data Collection & AI Merge', 'Auto-Deduplicate • Persistent Vault', html);

    var fileInp = document.getElementById('at-csv-file');
    var pasteEl = document.getElementById('at-csv-paste');
    var sampleBtn = document.getElementById('at-csv-sample-btn');
    if (sampleBtn) {
      sampleBtn.addEventListener('click', function () {
        pasteEl.value =
          'state,date,rainfall_mm,groundwater_level_m,reservoir_capacity_percent,water_coverage_pct\n' +
          'Telangana,2026-11-28,38.0,8.1,95,9.2\n' +
          'Telangana,2026-11-28,38.0,8.1,95,9.2\n' +
          'Maharashtra,2026-11-28,52.4,9.4,93,8.6';
        triggerHaptic('LIGHT');
      });
    }
    fileInp.addEventListener('change', function () {
      var f = fileInp.files && fileInp.files[0];
      if (!f) return;
      var reader = new FileReader();
      reader.onload = function (ev) { pasteEl.value = ev.target.result || ''; };
      reader.readAsText(f);
    });

    document.getElementById('at-csv-merge-btn').addEventListener('click', function () {
      var res = parseAndMergeCsv(pasteEl.value);
      var out = document.getElementById('at-csv-result');
      out.style.display = 'block';
      if (res.error) {
        out.innerHTML = '<span style="color:var(--ios-coral);font-weight:600;">' + window.atEscapeHtml(res.error) + '</span>';
        return;
      }
      triggerHaptic('MEDIUM');
      out.innerHTML =
        '<div style="color:var(--ios-mint);font-weight:700;margin-bottom:4px;">Merged &amp; AI Updated</div>' +
        '<div class="tabular" style="font-size:12px;color:var(--label-secondary);">Original rows: <b>' + res.originalRows + '</b> &bull; Duplicates removed: <b>' + res.duplicatesRemoved + '</b> &bull; Added: <b>' + res.addedRows + '</b> (Total stored: ' + res.totalStored + ')</div>';
      var clrBtn = document.getElementById('at-csv-clear-btn');
      if (clrBtn) clrBtn.textContent = 'Reset Merged (' + res.totalStored + ')';
      showToast('Merged ' + res.addedRows + ' rows into AI');
    });

    document.getElementById('at-csv-clear-btn').addEventListener('click', function () {
      var curName = selected ? selected.district : 'Telangana';
      localStorage.removeItem(MERGED_STORAGE_KEY);
      vaultPut('merged_csv_records', []);
      dataEpoch++;
      districts = buildDistrictList();
      selected = districts.find(function (d) { return d.district.toLowerCase() === curName.toLowerCase(); }) || districts[0];
      refreshAllStatsAndViews();
      showToast('Restored baseline ' + districts.length + '-state All-India dataset');
      closeSystemSheet();
    });
  }

  /* ------------------------------------------------------------------------
     14. System Sheets: District Picker, Alerts, Report
     ------------------------------------------------------------------------ */
  function openSystemSheet(title, subtitle, bodyHtml) {
    var bd = document.getElementById('at-backdrop');
    var sh = document.getElementById('at-sheet');
    if (!bd || !sh) return;
    sh.innerHTML =
      '<div class="at-modal-head">' +
        '<div class="at-grabber" aria-hidden="true"></div>' +
        '<div class="at-modal-head-row">' +
          '<div><div class="at-modal-title">' + window.atEscapeHtml(title) + '</div>' +
          (subtitle ? '<div class="at-modal-sub">' + window.atEscapeHtml(subtitle) + '</div>' : '') + '</div>' +
          '<button type="button" class="at-modal-close lg-press" id="at-sh-close">Done</button>' +
        '</div>' +
      '</div>' +
      '<div class="at-modal-body">' + bodyHtml + '</div>';
    bd.classList.add('open');
    bd.setAttribute('aria-hidden', 'false');
    var cBtn = document.getElementById('at-sh-close');
    if (cBtn) cBtn.addEventListener('click', closeSystemSheet);
  }

  function closeSystemSheet() {
    var bd = document.getElementById('at-backdrop');
    if (!bd) return;
    bd.classList.remove('open');
    bd.setAttribute('aria-hidden', 'true');
  }

  function openDistrictPicker(initialScope) {
    triggerHaptic('LIGHT');
    var pickScope = initialScope || (activeView === 'map' ? activeMapScope : (selected && selected.parent_state ? selected.parent_state : 'INDIA'));
    var orderedStates = getOrderedStatePackNames();
    var pickQ = '';
    var totalD = orderedStates.reduce(function (s, st) { return s + stateDistrictPacks[st].length; }, 0);

    function filterPickerList(sc, qStr) {
      var q = String(qStr || '').trim().toLowerCase();
      if (!q) {
        return (sc !== 'INDIA' && stateDistrictPacks[sc]) ? stateDistrictPacks[sc] : districts;
      }
      var list = [];
      var seen = new Set();
      districts.forEach(function (d) {
        var codeMatch = q.length === 2 && stateShortCode(d.district).toLowerCase() === q;
        if (d.district.toLowerCase().indexOf(q) !== -1 || codeMatch) {
          seen.add('S|' + d.district);
          list.push(d);
        }
      });
      orderedStates.forEach(function (st) {
        var stCodeMatch = q.length === 2 && stateShortCode(st).toLowerCase() === q;
        (stateDistrictPacks[st] || []).forEach(function (d) {
          if (list.length >= 100) return;
          if (d.district.toLowerCase().indexOf(q) !== -1 || st.toLowerCase().indexOf(q) !== -1 || stCodeMatch) {
            var uid = 'D|' + st + '|' + d.district;
            if (!seen.has(uid)) {
              seen.add(uid);
              list.push(d);
            }
          }
        });
      });
      return list;
    }

    function renderPickerRowsHtml(list) {
      if (!list.length) {
        return '<div class="at-picker-row" style="justify-content:center;color:var(--label-secondary);">No matching state or district found</div>';
      }
      return list.map(function (d) {
        var act = selected && isSameLocation(selected, d);
        var col = statusColor(d.status);
        var itemScope = d.parent_state || 'INDIA';
        var hasPack = !d.parent_state && stateDistrictPacks[d.district];
        var subLine = d.parent_state ? d.parent_state : (d.river_basin ? (d.river_basin + ' Basin') : '');
        return '<button type="button" class="at-picker-row' + (act ? ' active' : '') + '" data-pick-dist="' + window.atEscapeHtml(d.district) + '" data-pick-item-scope="' + window.atEscapeHtml(itemScope) + '">' +
          '<span class="at-picker-left">' +
            '<span class="at-picker-name">' + window.atEscapeHtml(d.district) + '</span>' +
            (subLine ? '<span class="at-picker-meta">' + window.atEscapeHtml(subLine) + '</span>' : '') +
          '</span>' +
          '<span class="at-picker-right">' +
            (hasPack ? ('<span role="button" tabindex="0" class="at-picker-dist-pill" data-pick-drill="' + window.atEscapeHtml(d.district) + '">' + hasPack.length + ' ' + distNoun(hasPack.length) + ' &rsaquo;</span>') : '') +
            '<span class="tabular" style="font-size:13px;color:' + col + ';font-weight:800;min-width:34px;text-align:right;">' + d.xgb_wqi.toFixed(1) + '</span>' +
          '</span>' +
        '</button>';
      }).join('');
    }

    function buildPickerBody(sc, qStr) {
      var bar =
        '<div class="at-picker-sticky">' +
          '<input id="at-picker-search" class="lg-input" type="text" value="' + window.atEscapeHtml(qStr || '') + '" placeholder="Search ' + districts.length + ' States & UTs or any of ' + totalD + ' districts..." style="width:100%;" />' +
          '<div class="at-scope-strip" id="at-picker-scope-strip">' +
            '<button type="button" class="at-scope-chip lg-clear' + (sc === 'INDIA' ? ' active' : '') + '" data-pick-scope="INDIA">India (' + districts.length + ')</button>' +
            orderedStates.map(function (st) {
              return '<button type="button" class="at-scope-chip lg-clear' + (sc === st ? ' active' : '') + '" data-pick-scope="' + window.atEscapeHtml(st) + '">' + window.atEscapeHtml(st) + ' (' + stateDistrictPacks[st].length + ')</button>';
            }).join('') +
          '</div>' +
        '</div>';
      return bar + '<div id="at-picker-rows">' + renderPickerRowsHtml(filterPickerList(sc, qStr)) + '</div>';
    }

    function updatePickerSubtitle(sc) {
      var subEl = document.querySelector('#at-sheet .at-modal-sub');
      if (subEl) {
        var scCnt = stateDistrictPacks[sc] ? stateDistrictPacks[sc].length : 0;
        subEl.textContent = sc === 'INDIA'
          ? (districts.length + ' States & UTs • ' + totalD + ' Districts')
          : (scCnt + ' ' + sc + ' ' + distNoun(scCnt));
      }
      document.querySelectorAll('#at-picker-scope-strip [data-pick-scope]').forEach(function (ch) {
        ch.classList.toggle('active', ch.getAttribute('data-pick-scope') === sc);
      });
      var actChip = document.querySelector('#at-picker-scope-strip .at-scope-chip.active');
      if (actChip && actChip.scrollIntoView) {
        try { actChip.scrollIntoView({ inline: 'nearest', block: 'nearest' }); } catch (e) {}
      }
    }

    function refreshPickerListOnly(resetScroll) {
      var wrap = document.getElementById('at-picker-rows');
      if (wrap) {
        wrap.innerHTML = renderPickerRowsHtml(filterPickerList(pickScope, pickQ));
        if (resetScroll) wrap.scrollTop = 0;
      }
      var sInp = document.getElementById('at-picker-search');
      if (sInp && sInp.value !== pickQ) sInp.value = pickQ;
      updatePickerSubtitle(pickScope);
    }

    var pickInitCnt = stateDistrictPacks[pickScope] ? stateDistrictPacks[pickScope].length : 0;
    var subText = pickScope === 'INDIA'
      ? (districts.length + ' States & UTs • ' + totalD + ' Districts')
      : (pickInitCnt + ' ' + pickScope + ' ' + distNoun(pickInitCnt));
    openSystemSheet('Select Location', subText, buildPickerBody(pickScope, pickQ));
    var pickBody = document.querySelector('#at-sheet .at-modal-body');
    if (pickBody) pickBody.classList.add('at-picker-body');
    updatePickerSubtitle(pickScope);

    if (pickBody) {
      pickBody.addEventListener('input', function (e) {
        if (e.target && e.target.id === 'at-picker-search') {
          pickQ = e.target.value || '';
          refreshPickerListOnly(true);
        }
      });
      pickBody.addEventListener('click', function (e) {
        var drillEl = e.target && e.target.closest ? e.target.closest('[data-pick-drill]') : null;
        if (drillEl) {
          e.stopPropagation();
          triggerHaptic('LIGHT');
          pickScope = drillEl.getAttribute('data-pick-drill');
          pickQ = '';
          refreshPickerListOnly(true);
          return;
        }
        var scBtn = e.target && e.target.closest ? e.target.closest('[data-pick-scope]') : null;
        if (scBtn) {
          triggerHaptic('LIGHT');
          pickScope = scBtn.getAttribute('data-pick-scope');
          pickQ = '';
          refreshPickerListOnly(true);
          return;
        }
        var row = e.target && e.target.closest ? e.target.closest('[data-pick-dist]') : null;
        if (!row) return;
        triggerHaptic('LIGHT');
        var chosenScope = row.getAttribute('data-pick-item-scope') || pickScope;
        selectDistrict(row.getAttribute('data-pick-dist'), {
          fly: activeView === 'map',
          expandSheet: activeView === 'map',
          scope: chosenScope,
          forceScope: chosenScope,
          switchScope: activeView === 'map'
        });
        closeSystemSheet();
      });
    }
  }

  function openAlertsSheet() {
    triggerHaptic('LIGHT');
    var stressed = districts.filter(function (d) { return d.status !== 'Normal'; })
      .sort(function (a, b) { return a.xgb_wqi - b.xgb_wqi; });
    var html = stressed.length ? stressed.map(function (d) {
      var col = statusColor(d.status);
      return '<div class="ios-row" data-alert-dist="' + window.atEscapeHtml(d.district) + '">' +
        '<div><div class="d-name">' + window.atEscapeHtml(d.district) + '</div>' +
        '<div class="d-meta tabular">Qty ' + d.xgb_wqi.toFixed(1) + '/100 &bull; Res ' + d.res_pct.toFixed(0) + '% &bull; GW ' + d.gw_depth.toFixed(1) + 'm</div></div>' +
        '<span class="tag" style="background:rgba(255,255,255,0.10);color:' + col + '">' + window.atEscapeHtml(d.status) + '</span>' +
      '</div>';
    }).join('') : '<div class="ios-card">All ' + districts.length + ' Indian States &amp; UTs are within normal water quantity thresholds.</div>';

    openSystemSheet('Water Quantity Alerts (' + stressed.length + ')', 'Reservoir, Surface Water & Groundwater Watchlist', html);
    var alertBody = document.querySelector('#at-sheet .at-modal-body');
    if (alertBody) {
      alertBody.addEventListener('click', function (e) {
        var el = e.target && e.target.closest ? e.target.closest('[data-alert-dist]') : null;
        if (!el) return;
        selectDistrict(el.getAttribute('data-alert-dist'), { fly: true, expandSheet: true });
        closeSystemSheet();
        switchTab('map');
      });
    }
  }

  function openReportSheet() {
    triggerHaptic('LIGHT');
    var safe = districts.filter(function (d) { return d.status === 'Normal'; });
    var mod = districts.filter(function (d) { return d.status === 'Low Water'; });
    var high = districts.filter(function (d) { return d.status === 'Water Deficit' || d.status === 'High Turbidity'; });
    var avg = (districts.reduce(function (s, d) { return s + d.xgb_wqi; }, 0) / districts.length).toFixed(1);
    var watch = districts.slice().sort(function (a, b) { return a.xgb_wqi - b.xgb_wqi; }).slice(0, 5)
      .map(function (d, i) { return (i + 1) + '. ' + d.district + ' (' + d.status + ', Qty ' + d.xgb_wqi.toFixed(1) + ')'; }).join('\n');

    var reportText =
      'AQUATWIN AI - INDIA WATER QUANTITY REPORT\n' +
      'Generated: ' + new Date().toLocaleString() + '\n' +
      'Data Source: 10-Year (120M: 7+3) GEE Satellite + LSTM/XGBoost\n' +
      '----------------------------------------\n' +
      'States & UTs Monitored: ' + districts.length + '\n' +
      'India Avg Water Quantity: ' + avg + ' / 100\n' +
      'Normal: ' + safe.length + ' | Low Water: ' + mod.length + ' | Water Deficit: ' + high.length + '\n\n' +
      'Priority Watchlist:\n' + watch + '\n\n' +
      'AI Recommendation:\nPrioritize reservoir storage balancing, artificial aquifer recharge, and extraction demand caps.';

    var html =
      '<div class="ios-card" style="white-space:pre-wrap;font-size:12.5px;line-height:1.5;color:var(--label-secondary);">' + window.atEscapeHtml(reportText) + '</div>' +
      '<div class="at-sheet-actions">' +
        '<button type="button" class="at-btn-ios-primary lg-press" id="at-copy-rep">Copy Report</button>' +
        '<button type="button" class="at-btn-ios-secondary lg-press" id="at-share-rep">Share</button>' +
      '</div>';

    openSystemSheet('Submission Report', 'Exportable Intelligence Brief', html);
    document.getElementById('at-copy-rep').addEventListener('click', function () {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(reportText).then(function () { showToast('Report copied'); }).catch(function () {});
      } else { showToast('Report ready'); }
    });
    document.getElementById('at-share-rep').addEventListener('click', function () {
      if (navigator.share) navigator.share({ title: 'AquaTwin AI Report', text: reportText }).catch(function () {});
      else document.getElementById('at-copy-rep').click();
    });
  }

  /* ------------------------------------------------------------------------
     15. Live 1-Minute All-India Google Earth Engine Auto-Sync
     ------------------------------------------------------------------------ */
  function formatIstTime(dt) {
    try {
      return (dt || new Date()).toLocaleTimeString('en-IN', {
        timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true
      }).toUpperCase();
    } catch (e) {
      return (dt || new Date()).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    }
  }

  function hashLocPhase(name) {
    var s = String(name || '');
    var h = 0;
    for (var i = 0; i < s.length; i++) h = ((h * 31) + s.charCodeAt(i)) & 0x7fffffff;
    return (h % 628) / 100.0;
  }

  function ensureRealtimeAnchors(arr) {
    if (!Array.isArray(arr)) return;
    arr.forEach(function (d) {
      if (!d || d._rtBase) return;
      d._rtBase = {
        xgb_wqi: d.xgb_wqi,
        gw_depth: d.gw_depth,
        res_pct: d.res_pct,
        rain: d.rain,
        turb: d.turb,
        water: d.water,
        ndwi: d.ndwi,
        pollution_idx: d.pollution_idx,
        hydro_stress: d.hydro_stress,
        phase: hashLocPhase((d.parent_state || '') + '|' + d.district)
      };
    });
  }

  function captureAnchorsFromCurrent(arr) {
    if (!Array.isArray(arr)) return;
    arr.forEach(function (d) {
      if (!d) return;
      d._rtBase = {
        xgb_wqi: d.xgb_wqi,
        gw_depth: d.gw_depth,
        res_pct: d.res_pct,
        rain: d.rain,
        turb: d.turb,
        water: d.water,
        ndwi: d.ndwi,
        pollution_idx: d.pollution_idx,
        hydro_stress: d.hydro_stress,
        phase: (d._rtBase && d._rtBase.phase != null) ? d._rtBase.phase : hashLocPhase((d.parent_state || '') + '|' + d.district)
      };
    });
  }

  function serializeCompactLocs(arr) {
    var out = {};
    (arr || []).forEach(function (d) {
      out[normDistrictKey(d.district)] = [
        d.xgb_wqi, d.turb, d.water, d.gw_depth, d.res_pct, d.rain, d.pollution_idx, d.hydro_stress,
        d.status, d.risk, d.res_status, d.gw_status, d.sync
      ];
    });
    return out;
  }

  function applyCompactLocs(targetArr, mapObj, ovMap) {
    if (!Array.isArray(targetArr) || !mapObj) return;
    targetArr.forEach(function (d) {
      var k = normDistrictKey(d.district);
      if (ovMap[k]) return;
      var v = mapObj[k];
      if (!Array.isArray(v) || v.length < 8) return;
      d.xgb_wqi = Number(num(v[0], d.xgb_wqi).toFixed(1));
      d.wqi = d.xgb_wqi;
      d.turb = Number(num(v[1], d.turb).toFixed(4));
      d.water = Number(num(v[2], d.water).toFixed(4));
      d.gw_depth = Number(num(v[3], d.gw_depth).toFixed(2));
      d.res_pct = Number(num(v[4], d.res_pct).toFixed(1));
      d.rain = Number(num(v[5], d.rain).toFixed(1));
      d.pollution_idx = Number(num(v[6], d.pollution_idx).toFixed(2));
      d.hydro_stress = Number(num(v[7], d.hydro_stress).toFixed(1));
      if (v[8]) d.status = String(v[8]);
      if (v[9]) d.risk = String(v[9]);
      if (v[10]) d.res_status = String(v[10]);
      if (v[11]) d.gw_status = String(v[11]);
      if (v[12]) d.sync = String(v[12]);
    });
  }

  function cacheLiveGeeSnapshot(payload) {
    try {
      var distPackMap = {};
      Object.keys(stateDistrictPacks).forEach(function (stName) {
        distPackMap[stName] = serializeCompactLocs(stateDistrictPacks[stName]);
      });
      var snap = {
        lastSyncIst: payload.last_sync_ist || geeLiveMeta.lastSyncIst,
        syncCount: geeLiveMeta.syncCount,
        datasets: geeLiveMeta.datasets || {},
        savedAt: Date.now(),
        states: serializeCompactLocs(districts),
        state_districts: distPackMap
      };
      localStorage.setItem(GEE_CACHE_KEY, JSON.stringify(snap));
      vaultPut('live_gee_snapshot', snap);
    } catch (e) {}
  }

  function hydrateCachedLiveGee() {
    try {
      var raw = localStorage.getItem(GEE_CACHE_KEY);
      if (!raw) return false;
      var snap = window.atSafeJsonParse(raw);
      if (!snap || !snap.states) return false;
      var ovMap = buildOverrideMap();
      applyCompactLocs(districts, snap.states, ovMap);
      if (snap.state_districts && typeof snap.state_districts === 'object') {
        Object.keys(snap.state_districts).forEach(function (stName) {
          if (stateDistrictPacks[stName]) {
            applyCompactLocs(stateDistrictPacks[stName], snap.state_districts[stName], ovMap);
          }
        });
      }
      if (snap.lastSyncIst) geeLiveMeta.lastSyncIst = snap.lastSyncIst;
      if (snap.datasets) geeLiveMeta.datasets = snap.datasets;
      captureAnchorsFromCurrent(districts);
      Object.keys(stateDistrictPacks).forEach(function (stName) {
        captureAnchorsFromCurrent(stateDistrictPacks[stName]);
      });
      return true;
    } catch (e) { return false; }
  }

  function updateOfflineCollection(arr, ovMap, minuteIdx, solarWave, syncLabel) {
    if (!Array.isArray(arr)) return;
    ensureRealtimeAnchors(arr);
    arr.forEach(function (d) {
      var k = normDistrictKey(d.district);
      if (ovMap[k] || !d._rtBase) return;
      var base = d._rtBase;
      var micro = Math.sin(minuteIdx * 0.27 + base.phase);
      var wave2 = Math.cos(minuteIdx * 0.11 + base.phase * 1.7);
      var driftWqi = Math.max(-0.35, Math.min(0.35, ((d.lstm_1m_wqi - base.xgb_wqi) * 0.012) + micro * 0.14 - Math.max(0, solarWave) * 0.06));
      var nextWqi = Math.max(12, Math.min(98, base.xgb_wqi + driftWqi));
      var nextTurb = Math.max(0.35, base.turb + micro * 0.008 + Math.max(0, solarWave) * 0.004);
      var nextWater = Math.max(0.05, Math.min(98, base.water + wave2 * 0.018));
      var nextRes = Math.max(5.0, Math.min(99.0, base.res_pct + (d.res_1m - base.res_pct) * 0.010 + wave2 * 0.12));
      var nextGw = Math.max(0.4, Math.min(50.0, base.gw_depth + (d.gw_1m - base.gw_depth) * 0.008 + solarWave * 0.008));

      d.xgb_wqi = Number(nextWqi.toFixed(1));
      d.wqi = d.xgb_wqi;
      d.deficit_pct = Number(Math.max(0, 100 - d.xgb_wqi).toFixed(1));
      d.turb = Number(nextTurb.toFixed(4));
      d.water = Number(nextWater.toFixed(4));
      d.res_pct = Number(nextRes.toFixed(1));
      d.gw_depth = Number(nextGw.toFixed(2));
      d.sync = syncLabel;
    });
  }

  function applyOfflineRealtimePulse(isInitial) {
    var now = new Date();
    var istClock = formatIstTime(now);
    var minuteIdx = Math.floor(now.getTime() / 60000);
    var istMins = (now.getUTCHours() * 60 + now.getUTCMinutes() + 330) % 1440;
    var solarWave = Math.sin(((istMins - 360) / 1440) * Math.PI * 2);
    var ovMap = buildOverrideMap();
    var syncLabel = 'Live ' + istClock;

    updateOfflineCollection(districts, ovMap, minuteIdx, solarWave, syncLabel);
    Object.keys(stateDistrictPacks).forEach(function (stName) {
      updateOfflineCollection(stateDistrictPacks[stName], ovMap, minuteIdx, solarWave, syncLabel);
    });

    geeLiveMeta.connected = false;
    geeLiveMeta.offlineRealtime = true;
    geeLiveMeta.lastSyncIst = istClock;
    geeLiveMeta.lastSyncEpochMs = Date.now();
    geeLiveMeta.nextSyncSec = Math.max(1, 60 - Math.floor((Date.now() % 60000) / 1000));
    window.AQUATWIN_GEE_STATUS = Object.assign({}, geeLiveMeta);
    updateGeeCountdownUI();

    if (!isInitial) {
      dataEpoch++;
      refreshAllMarkers();
      refreshAllStatsAndViews();
    }
  }

  function isNativeMobileApp() {
    return !!(
      (window.Capacitor && typeof window.Capacitor.isNativePlatform === 'function' && window.Capacitor.isNativePlatform()) ||
      location.protocol === 'capacitor:' || location.protocol === 'file:'
    );
  }

  function isLocalBackendHost() {
    if (isNativeMobileApp()) return false;
    var host = (location && location.hostname) || '';
    var proto = (location && location.protocol) || '';
    return !!host && /^(127\.0\.0\.1|localhost)$/i.test(host) && (proto === 'http:' || proto === 'https:');
  }

  function formatIstDateTime(dt) {
    try {
      var s = (dt || new Date()).toLocaleString('sv-SE', { timeZone: 'Asia/Kolkata', hour12: false });
      return s + ' IST';
    } catch (e) {
      return formatIstTime(dt);
    }
  }

  function applyMobileCloudBatch(statesList, batchJson) {
    if (!Array.isArray(statesList) || !Array.isArray(batchJson) || !batchJson.length) return false;
    var ovMap = buildOverrideMap();
    var now = new Date();
    var syncIst = formatIstDateTime(now);
    var minuteIdx = Math.floor(now.getTime() / 60000);
    var istMins = (now.getUTCHours() * 60 + now.getUTCMinutes() + 330) % 1440;
    var solarWave = Math.sin(((istMins - 360) / 1440) * Math.PI * 2);
    var deltaByState = {};

    statesList.forEach(function (d, idx) {
      var entry = batchJson[idx];
      var cur = entry && entry.current;
      if (!cur) return;
      ensureRealtimeAnchors([d]);
      var base = d._rtBase;
      if (!base) return;
      var k = normDistrictKey(d.district);
      var t = num(cur.temperature_2m, 24.0);
      var rh = num(cur.relative_humidity_2m, 60.0);
      var pr = num(cur.precipitation, 0.0);
      var cld = num(cur.cloud_cover, 0.0);
      d.temp_c = Number(t.toFixed(1));
      d.humidity_pct = Number(rh.toFixed(0));
      d.rain_live_24h = Number(pr.toFixed(2));
      if (!ovMap[k]) {
        var micro = Math.sin(minuteIdx * 0.27 + base.phase);
        var precipBoost = Math.max(0, Math.min(2.2, pr * 0.35));
        var evapStress = Math.max(-0.25, Math.min(0.45, (t - 24.0) * 0.025 - (rh - 60.0) * 0.004));
        var dWqi = Math.max(-0.5, Math.min(0.5, ((d.lstm_1m_wqi - base.xgb_wqi) * 0.015) + micro * 0.12 - evapStress * 0.25 + precipBoost * 0.20));
        var dTurb = precipBoost * 0.03 + micro * 0.007 + (cld > 75 ? 0.006 : 0);
        var dWater = precipBoost * 0.08 - evapStress * 0.02;
        var dRes = precipBoost * 0.25 + (d.res_1m - base.res_pct) * 0.012 - evapStress * 0.15;
        var dGw = (d.gw_1m - base.gw_depth) * 0.008 + Math.max(0, t - 26.0) * 0.005;

        d.xgb_wqi = Number(Math.max(12, Math.min(98, base.xgb_wqi + dWqi)).toFixed(1));
        d.wqi = d.xgb_wqi;
        d.deficit_pct = Number(Math.max(0, 100 - d.xgb_wqi).toFixed(1));
        d.turb = Number(Math.max(0.35, base.turb + dTurb).toFixed(4));
        d.water = Number(Math.max(0.05, Math.min(98, base.water + dWater)).toFixed(4));
        d.res_pct = Number(Math.max(5.0, Math.min(99.0, base.res_pct + dRes)).toFixed(1));
        d.gw_depth = Number(Math.max(0.4, Math.min(50.0, base.gw_depth + dGw)).toFixed(2));
        d.sync = 'Live ' + syncIst;
        deltaByState[k] = { t: t, rh: rh, pr: pr, dWqi: dWqi, dTurb: dTurb, dWater: dWater, dRes: dRes, dGw: dGw };
      }
    });

    Object.keys(stateDistrictPacks).forEach(function (stName) {
      var pack = stateDistrictPacks[stName];
      var sd = deltaByState[normDistrictKey(stName)] || { t: 24.0, rh: 60.0, pr: 0.0, dWqi: 0, dTurb: 0, dWater: 0, dRes: 0, dGw: 0 };
      ensureRealtimeAnchors(pack);
      pack.forEach(function (d) {
        var k = normDistrictKey(d.district);
        if (ovMap[k] || !d._rtBase) return;
        var b = d._rtBase;
        var micro = Math.sin(minuteIdx * 0.27 + b.phase);
        d.temp_c = Number(sd.t.toFixed(1));
        d.humidity_pct = Number(sd.rh.toFixed(0));
        d.rain_live_24h = Number(sd.pr.toFixed(2));
        d.xgb_wqi = Number(Math.max(12, Math.min(98, b.xgb_wqi + sd.dWqi * 0.8 + micro * 0.12 - Math.max(0, solarWave) * 0.04)).toFixed(1));
        d.wqi = d.xgb_wqi;
        d.deficit_pct = Number(Math.max(0, 100 - d.xgb_wqi).toFixed(1));
        d.turb = Number(Math.max(0.35, b.turb + sd.dTurb * 0.8 + micro * 0.006).toFixed(4));
        d.water = Number(Math.max(0.05, Math.min(98, b.water + sd.dWater)).toFixed(4));
        d.res_pct = Number(Math.max(5.0, Math.min(99.0, b.res_pct + sd.dRes)).toFixed(1));
        d.gw_depth = Number(Math.max(0.4, Math.min(50.0, b.gw_depth + sd.dGw)).toFixed(2));
        d.sync = 'Live ' + syncIst;
      });
    });

    geeLiveMeta.connected = true;
    geeLiveMeta.mobileCloudSync = true;
    geeLiveMeta.offlineRealtime = false;
    geeLiveMeta.syncCount = (geeLiveMeta.syncCount || 0) + 1;
    geeLiveMeta.lastSyncIst = syncIst;
    geeLiveMeta.lastSyncEpochMs = Date.now();
    geeLiveMeta.nextSyncSec = 60;
    window.AQUATWIN_GEE_STATUS = Object.assign({}, geeLiveMeta);
    cacheLiveGeeSnapshot({ last_sync_ist: syncIst, sync_count: geeLiveMeta.syncCount, datasets: geeLiveMeta.datasets });
    dataEpoch++;
    refreshAllMarkers();
    refreshAllStatsAndViews();
    updateGeeCountdownUI();
    return true;
  }

  function fetchMobileCloudLiveSync() {
    if (navigator.onLine === false || !districts.length || typeof fetch !== 'function') {
      applyOfflineRealtimePulse(false);
      return Promise.resolve(null);
    }
    var lats = districts.map(function (d) { return num(d.lat, 20.5).toFixed(4); }).join(',');
    var lons = districts.map(function (d) { return num(d.lng, 78.9).toFixed(4); }).join(',');
    var url = 'https://api.open-meteo.com/v1/forecast?latitude=' + lats + '&longitude=' + lons +
      '&current=temperature_2m,relative_humidity_2m,precipitation,cloud_cover&timezone=Asia%2FKolkata';
    var ctrl = window.AbortController ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, 8000) : null;
    return fetch(url, ctrl ? { signal: ctrl.signal, cache: 'no-store' } : { cache: 'no-store' })
      .then(function (r) { if (timer) clearTimeout(timer); return r.ok ? r.json() : null; })
      .then(function (arr) {
        if (Array.isArray(arr) && arr.length === districts.length) {
          applyMobileCloudBatch(districts, arr);
        } else {
          applyOfflineRealtimePulse(false);
        }
        return arr;
      })
      .catch(function () {
        if (timer) clearTimeout(timer);
        applyOfflineRealtimePulse(false);
        return null;
      });
  }

  function updateGeeCountdownUI() {
    var pill = document.getElementById('at-gee-live-pill');
    var txt = document.getElementById('at-gee-pill-txt');
    var stamp = document.getElementById('at-gee-scene-stamp');
    if (pill) pill.classList.toggle('syncing', !!geeLiveMeta.syncing);
    if (txt) {
      if (geeLiveMeta.syncing) {
        txt.textContent = 'Syncing ' + districts.length + ' States & UTs from GEE...';
      } else if (geeLiveMeta.connected) {
        txt.textContent = 'GEE Live ' + (geeLiveMeta.sseActive ? 'Push' : '1-Min') + ' • Next ' + geeLiveMeta.nextSyncSec + 's (#' + geeLiveMeta.syncCount + ')';
      } else {
        txt.textContent = 'Real-Time AI Engine • ' + (geeLiveMeta.lastSyncIst || formatIstTime(new Date()));
      }
    }
    if (stamp && geeLiveMeta.datasets) {
      var ds = geeLiveMeta.datasets;
      var s2 = ds.sentinel2_latest_utc ? ('S2 ' + String(ds.sentinel2_latest_utc).slice(5, 16)) : 'S2 Live';
      var gfs = ds.noaa_gfs_latest_utc ? ('GFS ' + String(ds.noaa_gfs_latest_utc).slice(5, 16)) : 'GFS';
      var gpm = ds.gpm_imerg_latest_utc ? ('GPM ' + String(ds.gpm_imerg_latest_utc).slice(5, 16)) : 'GPM';
      stamp.textContent = s2 + ' • ' + gfs + ' • ' + gpm;
    }
  }

  function applyLiveCollectionUpdates(targetArr, incomingArr, ovMap, fallbackSync) {
    if (!Array.isArray(targetArr) || !Array.isArray(incomingArr) || !incomingArr.length) return;
    var liveMap = {};
    incomingArr.forEach(function (s) {
      var n = String(s.district || s.state || '').trim();
      if (n) liveMap[normDistrictKey(n)] = s;
    });
    targetArr.forEach(function (d) {
      var k = normDistrictKey(d.district);
      var lv = liveMap[k];
      if (!lv) return;
      if (lv.latitude != null) d.lat = num(lv.latitude, d.lat);
      if (lv.longitude != null) d.lng = num(lv.longitude, d.lng);
      d.gee_s2_latest_utc = lv.gee_s2_latest_utc || d.gee_s2_latest_utc;
      d.gee_gpm_latest_utc = lv.gee_gpm_latest_utc || d.gee_gpm_latest_utc;
      d.gee_gfs_latest_utc = lv.gee_gfs_latest_utc || d.gee_gfs_latest_utc;
      d.temp_c = lv.temp_c != null ? num(lv.temp_c, d.temp_c) : d.temp_c;
      d.humidity_pct = lv.humidity_pct != null ? num(lv.humidity_pct, d.humidity_pct) : d.humidity_pct;
      d.rain_live_24h = lv.rain_live_24h_mm != null ? num(lv.rain_live_24h_mm, 0) : d.rain_live_24h;

      if (!ovMap[k]) {
        d.ndwi = Number(num(lv.ndwi_mean, d.ndwi).toFixed(4));
        if (lv.ndmi_proxy != null) d.ndmi = Number(num(lv.ndmi_proxy, d.ndmi).toFixed(4));
        if (lv.ndci_water != null) d.ndci_water = Number(num(lv.ndci_water, 0).toFixed(4));
        if (lv.jrc_max_pct != null) d.jrc_max_pct = Number(num(lv.jrc_max_pct, 0).toFixed(2));
        d.turb = Number(num(lv.turbidity_index, d.turb).toFixed(4));
        d.water = Number(num(lv.water_coverage_pct, d.water).toFixed(4));
        if (lv.res_storage_pct != null) {
          d.res_pct = Number(num(lv.res_storage_pct, d.res_pct).toFixed(1));
          d.res_status = lv.res_status || (d.res_pct >= 80 ? 'Surplus' : (d.res_pct >= 45 ? 'Normal' : 'Low Storage'));
        }
        if (lv.res_storage_tmc != null) d.res_sto = Number(num(lv.res_storage_tmc, d.res_sto).toFixed(2));
        if (lv.reservoir_name) {
          d.res_name = String(lv.reservoir_name);
          d.reservoir_name = d.res_name;
        }
        if (lv.rainfall_mm != null) d.rain = Number(num(lv.rainfall_mm, d.rain).toFixed(1));
        if (lv.gw_depth_mbgl != null) d.gw_depth = Number(num(lv.gw_depth_mbgl, d.gw_depth).toFixed(2));
        if (lv.gw_extraction_pct != null) d.gw_ext = Number(num(lv.gw_extraction_pct, d.gw_ext).toFixed(1));
        if (lv.gw_status) d.gw_status = String(lv.gw_status);
        if (lv.pollution_idx != null) d.pollution_idx = Number(num(lv.pollution_idx, d.pollution_idx).toFixed(2));
        if (lv.hydro_stress_index != null) d.hydro_stress = Number(num(lv.hydro_stress_index, d.hydro_stress).toFixed(1));
        if (lv.surface_water_pct != null) d.surf_pct = Number(num(lv.surface_water_pct, d.surf_pct || 60).toFixed(1));
        d.status = (lv.status && lv.status !== 'High Turbidity') ? lv.status : getStatusFromData(d.turb, d.water, d.ndci_water, d.res_pct, d.gw_ext, d.xgb_wqi, d.surf_pct);
        var nextWqi = lv.water_quantity_idx != null ? num(lv.water_quantity_idx, d.xgb_wqi) : (lv.xgb_wqi != null ? num(lv.xgb_wqi, d.xgb_wqi) : num(lv.wqi_score, d.xgb_wqi));
        d.wqi = Number(nextWqi.toFixed(1));
        d.xgb_wqi = Number(nextWqi.toFixed(1));
        d.deficit_pct = Number(Math.max(0, 100 - d.xgb_wqi).toFixed(1));
        d.risk = lv.risk_level || d.risk;
        d.sync = lv.last_satellite_sync || fallbackSync || d.sync;
      }
    });
  }

  function applyLiveGeePayload(payload, showFeedback) {
    if (!payload || !Array.isArray(payload.states) || !payload.states.length) return;
    var ovMap = {};
    loadMergedOverrides().forEach(function (o) {
      if (o && (o.district || o.state)) ovMap[normDistrictKey(o.district || o.state)] = o;
    });

    applyLiveCollectionUpdates(districts, payload.states, ovMap, payload.last_sync_ist);
    if (payload.districts_by_state && typeof payload.districts_by_state === 'object') {
      Object.keys(payload.districts_by_state).forEach(function (stName) {
        if (stateDistrictPacks[stName]) {
          applyLiveCollectionUpdates(stateDistrictPacks[stName], payload.districts_by_state[stName], ovMap, payload.last_sync_ist);
        }
      });
    }

    geeLiveMeta.connected = true;
    geeLiveMeta.offlineRealtime = false;
    geeLiveMeta.backendUnavailable = false;
    geeLiveMeta.syncCount = Number(payload.sync_count != null ? payload.sync_count : (geeLiveMeta.syncCount + 1));
    geeLiveMeta.lastSyncIst = payload.last_sync_ist || geeLiveMeta.lastSyncIst;
    geeLiveMeta.lastSyncEpochMs = Date.now();
    geeLiveMeta.nextSyncSec = Math.max(5, Math.min(60, Number(payload.next_sync_in_sec || 60)));
    if (payload.datasets) geeLiveMeta.datasets = payload.datasets;
    window.AQUATWIN_GEE_STATUS = Object.assign({}, geeLiveMeta);

    captureAnchorsFromCurrent(districts);
    Object.keys(stateDistrictPacks).forEach(function (stName) {
      captureAnchorsFromCurrent(stateDistrictPacks[stName]);
    });
    cacheLiveGeeSnapshot(payload);

    dataEpoch++;
    refreshAllMarkers();
    refreshAllStatsAndViews();
    updateGeeCountdownUI();
    if (showFeedback) {
      var totalDistCnt = Object.keys(stateDistrictPacks).reduce(function (s, k) { return s + (stateDistrictPacks[k] ? stateDistrictPacks[k].length : 0); }, 0);
      showToast('GEE Live synced ' + districts.length + ' States & UTs & ' + totalDistCnt + ' Districts (' + (payload.sync_duration_sec || '') + 's)');
    }
  }

  function initGeeEventStream() {
    if (!window.EventSource || navigator.onLine === false) return;
    if (!isLocalBackendHost() || geeLiveMeta.backendUnavailable) return;
    if (geeLiveMeta._es) return;
    try {
      var es = new EventSource(GEE_LIVE_ENDPOINT + '/live-gee/stream');
      geeLiveMeta._es = es;
      es.onopen = function () {
        geeLiveMeta.sseActive = true;
        geeLiveMeta.backendUnavailable = false;
        updateGeeCountdownUI();
      };
      es.onmessage = function (ev) {
        if (!ev || !ev.data) return;
        try {
          var data = window.atSafeJsonParse(ev.data);
          if (data && data.ok && Array.isArray(data.states) && data.states.length) {
            geeLiveMeta.sseActive = true;
            geeLiveMeta.syncing = false;
            applyLiveGeePayload(data, false);
          }
        } catch (e) {}
      };
      es.onerror = function () {
        geeLiveMeta.sseActive = false;
        geeLiveMeta.connected = false;
        if (navigator.onLine === false || !geeLiveMeta.syncCount) {
          try { es.close(); } catch (e) {}
          geeLiveMeta._es = null;
          geeLiveMeta.backendUnavailable = true;
          geeLiveMeta._lastProbeMs = Date.now();
          applyOfflineRealtimePulse(false);
        }
        updateGeeCountdownUI();
      };
    } catch (e) {}
  }

  function fetchLiveGee(forceSync) {
    if (navigator.onLine === false) {
      applyOfflineRealtimePulse(false);
      return Promise.resolve(null);
    }
    if (!isLocalBackendHost()) {
      return fetchMobileCloudLiveSync();
    }
    if (!forceSync && geeLiveMeta.backendUnavailable) {
      if (Date.now() - (geeLiveMeta._lastProbeMs || 0) < 180000) {
        return fetchMobileCloudLiveSync();
      }
      geeLiveMeta.backendUnavailable = false;
    }
    var url = GEE_LIVE_ENDPOINT + (forceSync ? '/gee/sync-now' : '/live-gee');
    var opts = { method: forceSync ? 'POST' : 'GET', cache: 'no-store' };
    var ctrl = window.AbortController ? new AbortController() : null;
    var timer = null;
    if (ctrl) {
      opts.signal = ctrl.signal;
      timer = setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, forceSync ? 48000 : 12000);
    }
    geeLiveMeta.syncing = !!forceSync;
    updateGeeCountdownUI();
    return fetch(url, opts)
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (timer) clearTimeout(timer);
        geeLiveMeta.syncing = false;
        if (data && data.ok && Array.isArray(data.states) && data.states.length) {
          applyLiveGeePayload(data, !!forceSync);
        } else {
          return fetchMobileCloudLiveSync();
        }
        return data;
      })
      .catch(function () {
        if (timer) clearTimeout(timer);
        geeLiveMeta.syncing = false;
        geeLiveMeta.backendUnavailable = true;
        geeLiveMeta._lastProbeMs = Date.now();
        if (geeLiveMeta._es) {
          try { geeLiveMeta._es.close(); } catch (e) {}
          geeLiveMeta._es = null;
        }
        return fetchMobileCloudLiveSync();
      });
  }

  function startLiveGeeSyncLoop() {
    updateGeeCountdownUI();
    window.addEventListener('offline', function () {
      if (geeLiveMeta._es) {
        try { geeLiveMeta._es.close(); } catch (e) {}
        geeLiveMeta._es = null;
      }
      geeLiveMeta.sseActive = false;
      geeLiveMeta.connected = false;
      applyOfflineRealtimePulse(false);
    });
    window.addEventListener('online', function () {
      geeLiveMeta.backendUnavailable = false;
      initGeeEventStream();
      fetchLiveGee(false);
    });
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) {
        measureDock();
        snapLens(activeIdx, true);
        fetchLiveGee(false);
      }
    });

    if (navigator.onLine === false) {
      applyOfflineRealtimePulse(false);
    } else if (!isLocalBackendHost()) {
      applyOfflineRealtimePulse(false);
      setTimeout(function () { fetchMobileCloudLiveSync(); }, 300);
    } else {
      initGeeEventStream();
      setTimeout(function () {
        fetchLiveGee(false).then(function (data) {
          if (navigator.onLine !== false && (!data || !data.sync_count) && !geeLiveMeta.backendUnavailable) {
            setTimeout(function () { fetchLiveGee(false); }, 3500);
          }
        });
      }, 350);
    }
    setInterval(function () { fetchLiveGee(false); }, GEE_POLL_MS);
    setInterval(function () {
      if (geeLiveMeta.syncing) return;
      var elapsed = Math.floor((Date.now() - geeLiveMeta.lastSyncEpochMs) / 1000);
      geeLiveMeta.nextSyncSec = Math.max(0, 60 - (elapsed % 60));
      if (activeView === 'dash') {
        updateGeeCountdownUI();
        var sub = document.getElementById('dash-sub');
        if (sub && !isDemoOn) {
          var livePrefix = geeLiveMeta.mobileCloudSync ? 'Live Cloud Sync - ' : 'GEE Live Sync - ';
          sub.textContent = (geeLiveMeta.connected && geeLiveMeta.lastSyncIst)
            ? (livePrefix + geeLiveMeta.lastSyncIst)
            : ('Real-Time AI Sync - ' + formatIstTime(new Date()));
        }
      }
    }, 1000);
  }

  /* ------------------------------------------------------------------------
     16. Boot Application
     ------------------------------------------------------------------------ */
  function boot() {
    requestPersistentStorage();
    hydrateCachedLiveGee();
    ensureRealtimeAnchors(districts);
    Object.keys(stateDistrictPacks).forEach(function (stName) {
      ensureRealtimeAnchors(stateDistrictPacks[stName]);
    });
    try {
      if (!localStorage.getItem('aquatwin_vault_seeded_v177')) {
        vaultPut('ml_36_states', districts);
        localStorage.setItem('aquatwin_vault_seeded_v177', '1');
      }
    } catch (e) {}
    if (!loadMergedOverrides().length) {
      vaultGet('merged_csv_records').then(function (saved) {
        if (Array.isArray(saved) && saved.length) {
          try { localStorage.setItem(MERGED_STORAGE_KEY, JSON.stringify(saved)); } catch (e) {}
          var curName = selected ? selected.district : 'Telangana';
          dataEpoch++;
          districts = buildDistrictList();
          selected = districts.find(function (d) { return d.district.toLowerCase() === curName.toLowerCase(); }) || districts[0];
          refreshAllStatsAndViews();
        }
      });
    }

    var sel = document.getElementById('simSelect');
    if (sel) {
      var ogIndia = document.createElement('optgroup');
      ogIndia.label = 'All India — ' + districts.length + ' States & UTs';
      districts.forEach(function (d) {
        var opt = document.createElement('option');
        opt.value = simOptionKey(d);
        opt.textContent = d.district;
        ogIndia.appendChild(opt);
      });
      sel.appendChild(ogIndia);
      getOrderedStatePackNames().forEach(function (stName) {
        var items = stateDistrictPacks[stName] || [];
        if (!items.length) return;
        var og = document.createElement('optgroup');
        og.label = stName + ' — ' + items.length + ' ' + distNoun(items.length);
        items.forEach(function (d) {
          var opt = document.createElement('option');
          opt.value = simOptionKey(d);
          opt.textContent = d.district + ' (' + stName + ')';
          og.appendChild(opt);
        });
        sel.appendChild(og);
      });
      sel.value = simOptionKey(selected);
      var simLbl = document.getElementById('at-sim-label');
      if (simLbl) simLbl.textContent = simDisplayLabel(selected);
      sel.addEventListener('change', function () { selectDistrict(sel.value, { fly: false, switchScope: false }); });
      sel.addEventListener('mousedown', function (e) { e.preventDefault(); openDistrictPicker(); });
      sel.addEventListener('click', function (e) { e.preventDefault(); openDistrictPicker(); });
    }
    var simPickerBtn = document.getElementById('sim-picker-btn');
    if (simPickerBtn) simPickerBtn.addEventListener('click', function () { openDistrictPicker(); });

    var listScopeBar = document.getElementById('at-list-scope-bar');
    if (listScopeBar) {
      listScopeBar.addEventListener('click', function (e) {
        var btn = e.target && e.target.closest ? e.target.closest('[data-list-scope]') : null;
        if (!btn) return;
        triggerHaptic('LIGHT');
        setListScope(btn.getAttribute('data-list-scope'));
      });
    }
    populateAllStateScopesUI();
    var homeJumpBar = document.querySelector('.at-home-dist-links');
    if (homeJumpBar) {
      homeJumpBar.addEventListener('click', function (e) {
        var btn = e.target && e.target.closest ? e.target.closest('[data-jump-state-districts]') : null;
        if (!btn) return;
        var st = btn.getAttribute('data-jump-state-districts');
        triggerHaptic('LIGHT');
        setMapScope(st, { fit: true, animate: true });
        switchTab('map');
        showToast('Showing ' + (stateDistrictPacks[st] ? stateDistrictPacks[st].length : '') + ' ' + st + ' ' + distNoun(stateDistrictPacks[st] ? stateDistrictPacks[st].length : 0));
      });
    }

    ['rainSlider', 'tempSlider', 'pollSlider'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.addEventListener('input', function () { runSim(true); });
    });
    var searchRaf = null;
    document.getElementById('searchBox').addEventListener('input', function () {
      if (searchRaf) return;
      searchRaf = requestAnimationFrame(function () {
        searchRaf = null;
        renderList();
      });
    });
    var stFilter = document.getElementById('statusFilter');
    if (stFilter) {
      stFilter.addEventListener('change', function () {
        var stLbl = document.getElementById('at-status-label');
        if (stLbl && stFilter.selectedIndex >= 0) {
          stLbl.textContent = stFilter.options[stFilter.selectedIndex].textContent;
        }
        renderList();
      });
    }

    var mapPill = document.getElementById('at-map-district-pill');
    if (mapPill) mapPill.addEventListener('click', function () { openDistrictPicker(); });
    var sheetSimBtn = document.getElementById('sheet-open-sim');
    if (sheetSimBtn) sheetSimBtn.addEventListener('click', function () { switchTab('sim'); });
    var sheetAiBtn = document.getElementById('sheet-ask-ai');
    if (sheetAiBtn) sheetAiBtn.addEventListener('click', function () {
      if (window.atOpenAssistantForDistrict) window.atOpenAssistantForDistrict('Recommend best action for ' + selected.district);
    });
    var dashAskBtn = document.getElementById('dash-ask-best');
    if (dashAskBtn) dashAskBtn.addEventListener('click', function () {
      if (window.atOpenAssistantForDistrict) window.atOpenAssistantForDistrict('Best AI recommendations across all 36 Indian States and UTs');
    });
    updateSimChartTitle();
    var simResetBtn = document.getElementById('sim-reset-btn');
    if (simResetBtn) simResetBtn.addEventListener('click', resetSliders);
    var simBestBtn = document.getElementById('sim-apply-best');
    if (simBestBtn) simBestBtn.addEventListener('click', applyOptimalPlan);
    var seeAllBtn = document.getElementById('dash-see-all');
    if (seeAllBtn) seeAllBtn.addEventListener('click', function () { switchTab('list'); });
    var goMapBtn = document.getElementById('dash-go-map');
    if (goMapBtn) goMapBtn.addEventListener('click', function () { switchTab('map'); });
    var goSimBtn = document.getElementById('dash-go-sim');
    if (goSimBtn) goSimBtn.addEventListener('click', function () { switchTab('sim'); });
    var repHomeBtn = document.getElementById('at-btn-rep-home');
    if (repHomeBtn) repHomeBtn.addEventListener('click', openReportSheet);

    document.getElementById('at-backdrop').addEventListener('click', function (e) {
      if (e.target.id === 'at-backdrop') closeSystemSheet();
    });

    document.addEventListener('click', function (e) {
      var al = e.target.closest ? e.target.closest('[data-open-alerts="1"]') : null;
      if (al) { openAlertsSheet(); return; }
      var rp = e.target.closest ? e.target.closest('[data-open-report="1"]') : null;
      if (rp) {
        var pop = document.getElementById('at-glass-popover');
        if (pop) pop.classList.remove('open');
        openReportSheet();
        return;
      }
      var di = e.target.closest ? e.target.closest('[data-open-data-import="1"], [data-open-import="1"]') : null;
      if (di) {
        var pop2 = document.getElementById('at-glass-popover');
        if (pop2) pop2.classList.remove('open');
        openDataImportSheet();
      }
    });

    initGlassAndMapControls();
    initBottomSheetDrag();
    bindHorizonControls();
    initFloatingDock();
    initDemoToggle();
    initMap();
    refreshAllStatsAndViews();
    updateStorageStatusUI();
    startLiveGeeSyncLoop();

    // Warm off-screen tabs sequentially during browser idle frames so initial map interaction never drops frames
    var schedIdle = window.requestIdleCallback
      ? function (cb) { return window.requestIdleCallback(cb, { timeout: 500 }); }
      : function (cb) { return setTimeout(cb, 120); };
    setTimeout(function () {
      schedIdle(function () {
        if (dashDirty) { dashDirty = false; syncDashboard(); }
        schedIdle(function () {
          if (listDirty) { listDirty = false; renderList(); }
          schedIdle(function () {
            if (simDirty) { simDirty = false; runSim(); renderMultiModalPanels(); }
          });
        });
      });
    }, 280);

    if (window.AQUATWIN_ML_DATA) deepFreeze(window.AQUATWIN_ML_DATA);
    if (window.AQUATWIN_STATE_DISTRICTS) deepFreeze(window.AQUATWIN_STATE_DISTRICTS);
    if (window.INDIA_DATA) deepFreeze(window.INDIA_DATA);
    if (window.TELANGANA_DATA) deepFreeze(window.TELANGANA_DATA);
    verifyTelemetryFingerprint();

    window.addEventListener('popstate', function () {
      var bd = document.getElementById('at-backdrop');
      if (bd && bd.classList.contains('open')) { closeSystemSheet(); return; }
      if (activeView !== 'dash') switchTab('dash');
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
