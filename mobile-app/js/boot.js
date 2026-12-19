/* AquaTwin AI — Strict-CSP Boot & Service Worker Lifecycle (v1.172) */
(function () {
  'use strict';
  window.AQUATWIN_VERSION = '1.172';

  if (!('serviceWorker' in navigator)) return;
  var isNative = !!(
    (window.Capacitor && typeof window.Capacitor.isNativePlatform === 'function' && window.Capacitor.isNativePlatform()) ||
    location.protocol === 'capacitor:' || location.protocol === 'file:'
  );
  if (isNative) {
    navigator.serviceWorker.getRegistrations().then(function (regs) {
      return Promise.all(regs.map(function (r) { return r.unregister(); })).then(function () {
        if (window.caches && caches.keys) {
          return caches.keys().then(function (ks) {
            return Promise.all(ks.map(function (k) { return caches.delete(k); }));
          });
        }
      });
    }).catch(function () {});
    return;
  }
  var reloaded = false;
  navigator.serviceWorker.addEventListener('controllerchange', function () {
    if (reloaded) return;
    reloaded = true;
    window.location.reload();
  });
  window.addEventListener('load', function () {
    navigator.serviceWorker.register('./sw.js').catch(function () {});
  });
})();
