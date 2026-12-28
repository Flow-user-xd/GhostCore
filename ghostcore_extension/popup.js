// Shows what this profile tells pages.  The values are the ones the page script got at the last start (config.js).
const cfg = window.__ghost_tmp_cfg__ || {};
const show = (id, text) => { document.getElementById(id).textContent = text || 'not set'; };

// "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)" -> "NVIDIA GeForce RTX 3060"
const gpu = /^ANGLE \([^,]*, (.*?)(?: \(0x[0-9a-f]+\))? Direct3D/i.exec(cfg.webglRenderer || '');
show('gpu', gpu ? gpu[1] : cfg.webglRenderer);
show('hardware', cfg.cpuCores && `${cfg.cpuCores} threads · ${cfg.memoryGb} GB`);
show('screen', cfg.width && `${cfg.width} × ${cfg.height}`);
show('zone', cfg.timezone ? cfg.timezone.split('/').pop().replace(/_/g, ' ') : "this PC's");
show('language', (cfg.languages || []).slice(0, 2).join(', ') || "this PC's");
show('webrtc', { Engine: 'engine default', Chrome: 'public IP only', Disabled: 'switched off' }[cfg.webrtc]);
show('network', cfg.proxied ? 'through the proxy' : 'direct, no proxy');
document.getElementById('network').classList.toggle('warn', !cfg.proxied);
document.getElementById('test').addEventListener('click', () => { chrome.tabs.create({ url: 'https://browserleaks.com/canvas' }); });
