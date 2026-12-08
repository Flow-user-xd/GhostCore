self.__boot = { plat: navigator.platform, cores: navigator.hardwareConcurrency, tz: Intl.DateTimeFormat().resolvedOptions().timeZone, t: performance.now() };
importScripts('/audit.js'); onconnect = e => { const p = e.ports[0]; p.onmessage = () => __gcAudit('shared').then(r => { r.diag = { boot: self.__boot, plat: navigator.platform, now: performance.now() }; p.postMessage(r); }); };
