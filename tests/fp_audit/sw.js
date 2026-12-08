self.__boot = { origin: performance.timeOrigin, plat: navigator.platform, cores: navigator.hardwareConcurrency, t: performance.now() };
importScripts('/audit.js'); self.__boot2 = { plat: navigator.platform, t: performance.now() };
self.addEventListener('install', () => self.skipWaiting()); self.addEventListener('activate', e => e.waitUntil(clients.claim()));
self.addEventListener('message', e => { __gcAudit('service').then(r => { r.diag = { boot: self.__boot, boot2: self.__boot2, origin: performance.timeOrigin, plat: navigator.platform, now: performance.now() }; e.source.postMessage(r); }); });
