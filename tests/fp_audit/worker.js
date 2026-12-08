self.__boot = { plat: navigator.platform, cores: navigator.hardwareConcurrency, tz: Intl.DateTimeFormat().resolvedOptions().timeZone, t: performance.now() };
importScripts('/audit.js'); __gcAudit('worker').then(r => { r.diag = { boot: self.__boot, plat: navigator.platform, now: performance.now() }; postMessage(r); });
