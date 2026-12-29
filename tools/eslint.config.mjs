// The style check for the JavaScript (the run on GitHub uses it; nothing has to be installed for GhostCore itself):
//     npx --yes eslint@10.17.0 -c tools/eslint.config.mjs .
// Only what is a mistake, or soon becomes one: names nobody knows, values nobody uses, code nobody reaches.
const list = text => Object.fromEntries(text.trim().split(/\s+/).map(name => [name, 'readonly']));

// What browsers and workers offer.  A name that is missing here is either new to GhostCore, and belongs into the list, or a typing mistake.
const browser = list(`AbortController AnalyserNode Audio AudioBuffer BatteryManager Blob BroadcastChannel CSS CanvasRenderingContext2D CustomEvent DecompressionStream DOMParser DOMRect Element Event EventSource EventTarget File FileReader
  FontFace FormData Function HTMLCanvasElement HTMLElement HTMLIFrameElement HTMLImageElement Headers Image ImageData Intl IntersectionObserver MediaSource MessageChannel MutationObserver Navigator Node
  NodeFilter Notification OfflineAudioContext AudioContext OffscreenCanvas OffscreenCanvasRenderingContext2D Option Path2D PerformanceObserver PermissionStatus Plugin PluginArray MimeType MimeTypeArray RTCPeerConnection
  RTCRtpReceiver RTCRtpSender ReadableStream Request ResizeObserver Response SVGElement Screen SharedWorker SpeechSynthesisUtterance SpeechSynthesisVoice TextDecoder TextEncoder TextMetrics TransformStream URL
  URLSearchParams VideoFrame WebGL2RenderingContext WebGLRenderingContext WebSocket Window Worker WritableStream XMLHttpRequest addEventListener alert atob btoa cancelAnimationFrame clearInterval clearTimeout
  clients close confirm console createImageBitmap crossOriginIsolated crypto customElements devicePixelRatio document fetch getComputedStyle globalThis history indexedDB innerHeight innerWidth isSecureContext localStorage
  location matchMedia name navigator onconnect onmessage open outerHeight outerWidth parent performance postMessage queueMicrotask registration reportError requestAnimationFrame screen screenX screenY
  scrollTo self sessionStorage setInterval setTimeout skipWaiting speechSynthesis structuredClone top visualViewport window importScripts chrome`);
const node = list('require module process __dirname Buffer global');
const own = list('GCRules GCProxy GCImport __gcAudit');

const rules = Object.fromEntries(['no-undef', 'no-redeclare', 'no-dupe-keys', 'no-dupe-args', 'no-dupe-else-if', 'no-duplicate-case', 'no-unreachable', 'no-const-assign', 'no-func-assign', 'no-self-assign', 'no-self-compare',
  'no-unsafe-finally', 'no-unsafe-negation', 'use-isnan', 'valid-typeof', 'no-sparse-arrays', 'no-fallthrough', 'no-loss-of-precision', 'no-invalid-regexp', 'no-empty-character-class', 'no-async-promise-executor'].map(name => [name, 'error']));
rules['no-unused-vars'] = ['error', { args: 'none', caughtErrors: 'none' }];
rules['no-cond-assign'] = ['error', 'except-parens'];
rules['no-redeclare'] = ['error', { builtinGlobals: false }];

export default [
  { ignores: ['browser_core*/**', '_pre_fix_backup/**', '_retired/**', 'extension_library/**', 'backups/**', 'node_modules/**'] },
  { files: ['**/*.js'], languageOptions: { ecmaVersion: 2024, sourceType: 'script', globals: { ...browser, ...node, ...own } }, linterOptions: { reportUnusedDisableDirectives: 'off' }, rules }
];
