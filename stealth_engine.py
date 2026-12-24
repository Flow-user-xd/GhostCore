import os
import sys
import json
import time
import re
import struct
import hashlib
import secrets
import shutil
import subprocess
import urllib.request

import client_hints
import gpu_strings
import host_info
import profile_rules
try:
    import websockets
except ImportError:
    websockets = None

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

PORTABLE_CHROMIUM = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'browser_core', 'chrome.exe')

# Developers and CI can point GhostCore at any Chromium build (for example on Linux) with GHOSTCORE_CHROMIUM_PATH.
_ENV_CHROMIUM = os.environ.get('GHOSTCORE_CHROMIUM_PATH', '').strip()

BROWSER_CANDIDATES = ([_ENV_CHROMIUM] if _ENV_CHROMIUM else []) + [
    PORTABLE_CHROMIUM,
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
    r"C:\Program Files\Chromium\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Chromium\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
]

CHROME_EXEC = None
for b_path in BROWSER_CANDIDATES:
    if os.path.exists(b_path):
        CHROME_EXEC = b_path
        break

if not CHROME_EXEC:
    CHROME_EXEC = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

_VERSION_CACHE = {}
_VERSION_FALLBACK = ('153', '153.0.8010.36')


def _host(limits=True, wait=15.0):
    """What this PC really is (host_info: threads, memory, screen, Windows scale, Windows version), or None when unknown.
    `wait`: seconds to wait for the first read of the PC to finish (only matters right after an install or update)."""
    try:
        chrome = CHROME_EXEC or PORTABLE_CHROMIUM
        return host_info.limits(chrome, wait=wait) if limits else host_info.current(chrome, wait=wait)
    except Exception:
        return None


def claimed_hardware(cpu_cores, memory_gb, beyond_pc=False):
    """(navigator.hardwareConcurrency, navigator.deviceMemory) a profile reports: the thread count it claims, never more than this
    PC has (a website can measure the real count with parallel workers), and this PC's own deviceMemory (2, 4, 8, 16 or 32 on current
    Chrome): the Sec-CH-Device-Memory request header comes from the real RAM and cannot be changed without a second writer, so any
    other value in JavaScript would contradict it.  With beyond_pc (the profile's "allow claims this PC cannot really have" switch) the
    profile's own values are used: more threads than the PC has, another memory size; a website can catch both (see
    profile_rules.host_differences)."""
    prof = {'hardware': {'cpuCores': cpu_cores, 'memoryGb': memory_gb, 'beyondPc': bool(beyond_pc)}}
    host = _host()
    return profile_rules.reported_threads(prof, host), profile_rules.reported_device_memory(prof, host)


def machine_class(webgl_vendor, webgl_renderer):
    """'laptop' when the GPU the profile claims is one that comes in laptops (catalog kinds laptop-igpu / laptop-dgpu), otherwise
    'desktop' - also for a GPU the catalog does not know, because a desktop is what Chrome reports without a battery.  inject.js reads it to
    decide whether the profile has a battery at all (fix 21)."""
    try:
        g = profile_rules.gpu_spec(webgl_vendor, webgl_renderer)
    except Exception:
        g = None
    return 'laptop' if g is not None and str(g.get('kind', '')).startswith('laptop') else 'desktop'


def claimed_screen(width, height):
    """(width, height) in CSS pixels that a physical panel of width x height has on this PC: the panel divided by the Windows scale
    this PC really runs at (the screen a page sees is in CSS pixels; the scale itself is the real one and is never changed)."""
    return profile_rules.css_screen({'resolution': {'width': width, 'height': height}}, _host(limits=False))


def get_installed_chromium_version():
    """
    Detects the exact version of the portable or system Chromium executable.
    Returns (major_version, full_version), e.g. ('153', '153.0.8010.36').
    A successful detection is cached per executable (path + modification time), so the PowerShell lookup runs once,
    not on every dashboard refresh. When detection fails the fallback is reused for 60 s before trying again.
    """
    chrome_path = CHROME_EXEC or PORTABLE_CHROMIUM
    try:
        key = (chrome_path, os.path.getmtime(chrome_path)) if chrome_path and os.path.exists(chrome_path) else (chrome_path, None)
    except OSError:
        key = (chrome_path, None)
    hit = _VERSION_CACHE.get(key)
    if hit and (hit[1] is None or hit[1] > time.time()):
        return hit[0]
    value = _detect_installed_chromium_version(chrome_path)
    detected = value != _VERSION_FALLBACK
    _VERSION_CACHE.clear()
    _VERSION_CACHE[key] = (value, None if detected else time.time() + 60)
    return value


_VS_KEY = 'VS_VERSION_INFO'.encode('utf-16-le')


def _read_pe_product_version(path):
    """Product version of a Windows executable, read straight from its VERSIONINFO resource (no subprocess, no PowerShell).
    Looks for the VS_FIXEDFILEINFO block (signature 0xFEEF04BD) and returns e.g. '152.0.7977.82', or None.

    The four signature bytes alone are NOT proof of the block: chrome.exe 158 holds the same number as a constant inside its own code
    (the 'mov rbp, 0x00010000FEEF04BD' of a version-resource check), 1 MB before the real block, and the bytes after that constant were
    read as version 256.47404.40680.0 (every profile then claimed Chrome 256).  A real block is preceded by its key
    'VS_VERSION_INFO' (UTF-16, 32 bytes + padding) and its dwStrucVersion is 0x00010000; both are required."""
    try:
        with open(path, 'rb') as f:
            data = f.read(64 * 1024 * 1024)
    except OSError:
        return None
    sig = b'\xbd\x04\xef\xfe'
    pos = data.find(sig)
    while pos != -1:
        if pos + 24 <= len(data) and _VS_KEY in data[max(0, pos - 48):pos] \
                and struct.unpack_from('<I', data, pos + 4)[0] == 0x00010000:
            ms, ls = struct.unpack_from('<II', data, pos + 16)           # dwProductVersionMS / LS
            parts = (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
            if 60 <= parts[0] <= 400 and parts[2] > 0:
                return '.'.join(str(p) for p in parts)
        pos = data.find(sig, pos + 1)
    return None


def _manifest_version_next_to(chrome_path):
    """Chromium for Windows drops '<version>.manifest' next to chrome.exe. Old versions are left behind when a newer
    zip is unpacked over the same folder, so the highest number is NOT necessarily the installed one: pick the one
    written together with chrome.exe (closest modification time)."""
    cdir = os.path.dirname(os.path.abspath(chrome_path))
    try:
        names = [f[:-9] for f in os.listdir(cdir) if f.endswith('.manifest') and re.match(r'^\d+\.[\d.]+\.manifest$', f)]
        if not names:
            return None
        exe_time = os.path.getmtime(chrome_path)
        return min(names, key=lambda v: abs(os.path.getmtime(os.path.join(cdir, v + '.manifest')) - exe_time))
    except OSError:
        return None


def _detect_installed_chromium_version(chrome_path):
    if chrome_path and os.path.exists(chrome_path):
        if sys.platform == 'win32':
            ver = _read_pe_product_version(chrome_path) or _manifest_version_next_to(chrome_path)
            if not ver:
                try:
                    res = subprocess.run(
                        ['powershell', '-NoProfile', '-Command', f"(Get-Item -LiteralPath '{chrome_path}').VersionInfo.ProductVersion"],
                        capture_output=True, text=True, timeout=5
                    )
                    ver = res.stdout.strip()
                except Exception:
                    ver = ''
        else:
            ver = ''
            try:                                       # Linux / macOS: the browser prints its own version
                res = subprocess.run([chrome_path, '--version'], capture_output=True, text=True, timeout=5)
                m = re.search(r'(\d+\.\d+\.\d+\.\d+)', res.stdout or '')
                ver = m.group(1) if m else ''
            except Exception:
                ver = ''
        if ver and re.match(r'^\d+\.[\d.]+', ver):
            return ver.split('.')[0], ver
    return _VERSION_FALLBACK

OLD_PROFILES_DIR = os.path.join(os.path.expanduser('~'), 'GhostCoreProfiles')
NEW_PROFILES_DIR = os.path.join(os.path.expanduser('~'), 'GhostCoreProfiles')
PROFILES_DIR = NEW_PROFILES_DIR if (os.path.exists(NEW_PROFILES_DIR) or not os.path.exists(OLD_PROFILES_DIR)) else OLD_PROFILES_DIR
os.makedirs(PROFILES_DIR, exist_ok=True)

GHOST_EXT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ghostcore_extension')
OMNI_EXT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ghostcore_extension')
EXTENSION_TEMPLATE_DIR = GHOST_EXT_DIR if os.path.exists(GHOST_EXT_DIR) else OMNI_EXT_DIR


def compute_profile_fingerprint_seeds(seed_str):
    """Compute unique fingerprint noise seeds from seed string or profile ID using SHA256."""
    hash_val = int(hashlib.sha256(str(seed_str).encode('utf-8')).hexdigest(), 16)
    # Generate -1, 0, or +1 micro-noise delta per channel: subtle, zero visual artifacts, non-wrapping
    r_delta = ((hash_val) % 3) - 1
    g_delta = ((hash_val >> 8) % 3) - 1
    b_delta = ((hash_val >> 16) % 3) - 1
    if r_delta == 0 and g_delta == 0 and b_delta == 0:
        r_delta = 1
    stride = ((hash_val >> 24) % 8) + 4                # 4-11 (pixel stride)
    return {
        'canvasR': r_delta,
        'canvasG': g_delta,
        'canvasB': b_delta,
        'canvasStride': stride,
        # Where the noise starts and a 32-bit salt that decides, pixel by pixel, whether the +-1 goes up or down.
        # Delta / stride alone gave only 208 different patterns (two profiles in 20 shared one more often than not);
        # the salt makes the pattern effectively unique per profile while staying identical for the same profile
        # in every tab, iframe and worker.
        'canvasSalt': (hash_val >> 40) & 0xFFFFFFFF,
        'canvasPhase': (hash_val >> 72) % stride,
        'audioNoise': ((hash_val >> 32) % 9000000 + 1000000) / 1e14,   # 1e-8 .. 1e-7, about 9 million values
    }


def _canvas_dict(seeds):
    """The canvas-noise parameters as one object (page extension, worker shim and native workers all use the same one)."""
    return {"r": seeds['canvasR'], "g": seeds['canvasG'], "b": seeds['canvasB'], "stride": seeds['canvasStride'],
            "salt": seeds['canvasSalt'], "phase": seeds['canvasPhase']}


def resolve_and_unpack_extension(ext_path, user_data_dir):
    """
    Ensures an extension path points to a valid directory containing manifest.json.
    Automatically handles:
    - Direct extension folders with manifest.json.
    - Subdirectories (dist/, build/, extension/, etc.).
    - ZIP archives (.zip) extracted into unpacked_extensions.
    - CRX packages (.crx CRX2/CRX3) extracted into unpacked_extensions.
    """
    if not ext_path or not isinstance(ext_path, str):
        return None
    ext_path = ext_path.strip()
    if not os.path.exists(ext_path):
        return None

    import zipfile, struct, io

    # 1. Unpack CRX or ZIP files
    if os.path.isfile(ext_path):
        unpack_base = os.path.join(user_data_dir, 'unpacked_extensions')
        os.makedirs(unpack_base, exist_ok=True)
        base_name = "".join(c if c.isalnum() else "_" for c in os.path.splitext(os.path.basename(ext_path))[0])
        target_dir = os.path.join(unpack_base, base_name)

        try:
            with open(ext_path, 'rb') as f:
                header = f.read(16)

            zip_bytes = None
            if header.startswith(b'Cr24'):
                # CRX file parsing
                version = struct.unpack('<I', header[4:8])[0]
                with open(ext_path, 'rb') as f:
                    full_data = f.read()
                if version == 3:
                    header_len = struct.unpack('<I', full_data[8:12])[0]
                    zip_offset = 12 + header_len
                    zip_bytes = io.BytesIO(full_data[zip_offset:])
                elif version == 2:
                    pub_len = struct.unpack('<I', full_data[8:12])[0]
                    sig_len = struct.unpack('<I', full_data[12:16])[0]
                    zip_offset = 16 + pub_len + sig_len
                    zip_bytes = io.BytesIO(full_data[zip_offset:])
            elif header.startswith(b'PK\x03\x04') or ext_path.lower().endswith('.zip'):
                zip_bytes = ext_path

            if zip_bytes is not None:
                os.makedirs(target_dir, exist_ok=True)
                with zipfile.ZipFile(zip_bytes) as zf:
                    zf.extractall(target_dir)
                ext_path = target_dir
        except Exception as ex:
            print(f"[Stealth Engine] Error unpacking extension archive {ext_path}: {ex}", flush=True)
            return None

    # 2. Locate directory with manifest.json
    if os.path.isdir(ext_path):
        if os.path.exists(os.path.join(ext_path, 'manifest.json')):
            return ext_path

        for sub in ['dist', 'build', 'extension', 'src']:
            sub_path = os.path.join(ext_path, sub)
            if os.path.exists(os.path.join(sub_path, 'manifest.json')):
                return sub_path

        try:
            for item in os.listdir(ext_path):
                sub_path = os.path.join(ext_path, item)
                if os.path.isdir(sub_path) and os.path.exists(os.path.join(sub_path, 'manifest.json')):
                    return sub_path
        except Exception:
            pass

    return None

def prepare_profile_extension(profile_id, user_data_dir, webgl_vendor, webgl_renderer, cpu_cores, memory_gb, timezone_id="", width=1920, height=1080, useragent="", fingerprint_seed=None, locale="", accept_language="", webrtc="Engine", cdp_workers=None, os_name=None, beyond_pc=False):
    """
    Create a per-profile copy of the GhostCore extension with unique config.js.
    Returns the path to the per-profile extension directory.
    """
    ext_dir = os.path.join(user_data_dir, 'ghostcore_ext')
    os.makedirs(ext_dir, exist_ok=True)

    # Copy all template files reliably, overwriting existing files
    for item in os.listdir(EXTENSION_TEMPLATE_DIR):
        src_item = os.path.join(EXTENSION_TEMPLATE_DIR, item)
        dst_item = os.path.join(ext_dir, item)
        if os.path.isdir(src_item):
            shutil.copytree(src_item, dst_item, dirs_exist_ok=True)
        else:
            try:
                shutil.copy2(src_item, dst_item)
            except Exception:
                pass

    # Clean any stale legacy flags in existing user_data_dir/launch.bat
    bat_path = os.path.join(user_data_dir, 'launch.bat')
    if os.path.exists(bat_path):
        try:
            with open(bat_path, 'r', encoding='utf-8') as bf:
                bat_txt = bf.read()
            if '--extensions-on-chrome-urls' in bat_txt or '--disable-popup-blocking' in bat_txt:
                bat_txt = bat_txt.replace('--extensions-on-chrome-urls', '').replace('--disable-popup-blocking', '')
                with open(bat_path, 'w', encoding='utf-8') as bf:
                    bf.write(bat_txt)
        except Exception:
            pass

    # Clear temporary browser cache only (never wipe user extensions or their Service Worker storage)
    default_dir = os.path.join(user_data_dir, 'Default')
    for dname in ['Cache']:
        target_cache = os.path.join(default_dir, dname)
        if os.path.exists(target_cache):
            try:
                shutil.rmtree(target_cache, ignore_errors=True)
            except Exception:
                pass

    webgpu_vendor, webgpu_arch = gpu_strings.webgpu_adapter(webgl_renderer)
    # Compute unique seeds for this profile using fingerprint_seed if available
    seed_str = fingerprint_seed or profile_id
    seeds = compute_profile_fingerprint_seeds(seed_str)
    major_v, full_v = get_installed_chromium_version()

    # Workers: with the DevTools supervisor every worker gets the shim natively; without it the extension has to
    # prepend a (more limited) copy to the blob workers a page creates.
    use_cdp_workers = _supervisor_enabled() if cdp_workers is None else bool(cdp_workers)
    threads, dev_mem = claimed_hardware(cpu_cores, memory_gb, beyond_pc)
    css_w, css_h = claimed_screen(width, height)
    inset_w, inset_h = host_info.avail_inset(os_name or (_host(limits=False) or {}).get('os') or 'Windows 10', _host(limits=False))
    ua_for_workers = build_ua_override_params(useragent or '', webgl_vendor, webgl_renderer, accept_language, locale, fingerprint_seed, profile_id, os_name)
    plain_langs = [l for l in ua_for_workers.get('acceptLanguage', '').split(',') if l]
    ua_meta = ua_for_workers.get('userAgentMetadata', {})
    worker_shim_fallback = '' if use_cdp_workers else build_worker_shim(
        dev_mem, webgl_vendor, webgl_renderer, ua_for_workers.get('platform', ''),
        extra={"hardwareConcurrency": threads,
               "userAgent": useragent or '', "appVersion": re.sub(r'^Mozilla/', '', useragent or ''), "languages": plain_langs,
               "language": (locale or (plain_langs[0] if plain_langs else ''))},
        canvas=_canvas_dict(seeds), rtc_off=profile_rules.webrtc_mode(webrtc) == 'Disabled')

    # Generate the per-profile config.js inside an IIFE (zero top-level variable leaks)
    config_content = f"""// GhostCore Profile Config - Auto-generated for: {profile_id}
(function() {{
  const cfg = {{
    profileId: {json.dumps(profile_id)},
    userAgent: {json.dumps(useragent)},
    chromeMajorVersion: {json.dumps(major_v)},
    chromeFullVersion: {json.dumps(full_v)},
    uaBrands: {json.dumps(ua_meta.get('brands', []))},
    uaFullVersionList: {json.dumps(ua_meta.get('fullVersionList', []))},
    webgpuVendor: {json.dumps(webgpu_vendor)},
    webgpuArch: {json.dumps(webgpu_arch)},
    width: {int(css_w)},     // the screen a page sees, in CSS pixels: the claimed panel divided by this PC's real Windows scale
    height: {int(css_h)},
    availInsetW: {int(inset_w)},     // screen.width - screen.availWidth / screen.height - screen.availHeight: the taskbar (real value on this PC's own system)
    availInsetH: {int(inset_h)},
    canvasR: {seeds['canvasR']},
    canvasG: {seeds['canvasG']},
    canvasB: {seeds['canvasB']},
    canvasStride: {seeds['canvasStride']},
    canvasSalt: {seeds['canvasSalt']},
    canvasPhase: {seeds['canvasPhase']},
    webglVendor: {json.dumps(webgl_vendor)},
    webglRenderer: {json.dumps(webgl_renderer)},
    cpuCores: {int(threads)},  // what navigator.hardwareConcurrency reports: the claimed thread count, never more than this PC has
    memoryGb: {int(dev_mem)},  // what navigator.deviceMemory reports: this PC's own Chrome value (the Device-Memory header is the real one)
    machineClass: {json.dumps(machine_class(webgl_vendor, webgl_renderer))},  // 'laptop' or 'desktop', from the claimed GPU: decides what navigator.getBattery() reports
    uaPlatformVersion: {json.dumps(ua_meta.get('platformVersion', '10.0.0'))},
    audioNoise: {seeds['audioNoise']:.16f},
    timezone: {json.dumps(timezone_id)},
    locale: {json.dumps(locale)},
    acceptLanguage: {json.dumps(accept_language)},
    webrtc: {json.dumps(profile_rules.webrtc_mode(webrtc))},
    cdpWorkers: {json.dumps(bool(use_cdp_workers))},
    workerShim: {json.dumps(worker_shim_fallback)},
    searchEngine: "duckduckgo"
  }};
  if (typeof self !== 'undefined' && typeof window === 'undefined') {{
    self.__GHOST_CONFIG = cfg;
    self.__OMNI_CONFIG = cfg;
  }}
  if (typeof window !== 'undefined') {{
    try {{
      Object.defineProperty(window, '__ghost_tmp_cfg__', {{
        value: cfg,
        configurable: true,
        enumerable: false,
        writable: true
      }});
      Object.defineProperty(window, '__omni_tmp_cfg__', {{
        value: cfg,
        configurable: true,
        enumerable: false,
        writable: true
      }});
    }} catch (e) {{
      window.__GHOST_CONFIG = cfg;
      window.__OMNI_CONFIG = cfg;
    }}
  }}
}})();
"""

    config_path = os.path.join(ext_dir, 'config.js')
    with open(config_path, 'w', encoding='utf-8') as f:
        f.write(config_content)

    print(f"[Stealth Engine] Extension prepared for {profile_id}:", flush=True)
    print(f"  Canvas noise: R={seeds['canvasR']}, G={seeds['canvasG']}, B={seeds['canvasB']}, stride={seeds['canvasStride']}", flush=True)
    print(f"  WebGL: {webgl_vendor} / {webgl_renderer}", flush=True)
    print(f"  Hardware: {threads} threads, reports {dev_mem} GB RAM (profile claims {cpu_cores} threads, {memory_gb} GB)", flush=True)
    print(f"  Audio noise: {seeds['audioNoise']:.16f}", flush=True)
    print(f"  Timezone: {timezone_id}", flush=True)

    return ext_dir



def plain_language_list(accept_language="", locale=""):
    """The language list a profile claims, without weights: ['de-DE', 'de', 'en-US', 'en'].  The profile's Accept-Language when it has one,
    else its locale followed by English, else English (US).  The one place this is worked out: the DevTools override, the browser's own language
    setting (apply_accept_languages), navigator.languages in config.js and the worker shim all start from it."""
    eff_lang = accept_language.strip() if (accept_language and accept_language.strip()) else ("en-US,en;q=0.9" if not locale else f"{locale},en;q=0.9")
    return [l.split(';')[0].strip() for l in eff_lang.split(',') if l.strip()]


def accept_languages_in_prefs_enabled():
    """GHOSTCORE_ACCEPT_LANG_PREF=0 turns fix 22 off (the DevTools override sends Accept-Language again, which moves it after User-Agent)."""
    return os.environ.get('GHOSTCORE_ACCEPT_LANG_PREF', '1').strip() != '0'


def apply_accept_languages(prefs, accept_language="", locale=""):
    """Fix 22: write the profile's language list into the browser's OWN language setting (`intl.accept_languages` in the profile's Preferences),
    the way a person sets it in chrome://settings/languages.  Chrome then builds the Accept-Language header itself, in its own position in the
    request (last), and navigator.languages says the same in pages and workers.  Sending it through the DevTools user-agent override instead
    puts the header right after User-Agent, which an ordinary Chrome never does (HTTP header order is part of what bot managers measure).
    `prefs` is the parsed Preferences dict, changed in place.  Returns True when the setting was written (the caller then leaves
    acceptLanguage out of the DevTools override), False when it was not (switched off, or a language entry that is not a plain tag)."""
    langs = plain_language_list(accept_language, locale)
    if not accept_languages_in_prefs_enabled() or not profile_rules.valid_language_list(langs) or not isinstance(prefs, dict):
        return False
    if not isinstance(prefs.get('intl'), dict):
        prefs['intl'] = {}
    prefs['intl']['accept_languages'] = ','.join(langs)
    return True


def build_ua_override_params(ua_str, webgl_vendor, webgl_renderer, accept_language="", locale="", fingerprint_seed=None, profile_id="prof-1", os_name=None):
    """Native User-Agent + Client Hints override: the one place the profile's browser identity is compiled.
    The brand list comes from client_hints.brand_lists() (Chromium's own algorithm), and the DevTools emulation, the worker
    shim and the extension fallback all read this result, so headers and JavaScript cannot disagree.  Windows only."""
    installed_major, installed_full = get_installed_chromium_version()
    m = re.search(r'Chrome/(\d+)\.([\d.]+)', ua_str or '')
    c_major = m.group(1) if m else installed_major
    if c_major == installed_major:
        c_full = installed_full
    elif m and m.group(2) != "0.0.0":
        c_full = f"{c_major}.{m.group(2)}"
    else:
        c_full = f"{c_major}.0.8010.36"
    brands, full_list = client_hints.brand_lists(c_major, c_full, google_chrome=True)
    # Chrome reports "x86" even on 64-bit Windows.  platformVersion is what Windows itself reports to this browser (read once from the
    # real browser by host_info: 10.0.0 on Windows 10, 13.0.0 ... 19.0.0 on Windows 11 builds), so the header and navigator.userAgentData
    # agree with the PC; a claim that is not this PC's own system gets the generic value of that Windows version.
    host = _host(limits=False)
    plat_ver = host_info.platform_version_for(os_name or (host or {}).get('os') or 'Windows 10', host)
    os_name, nav_platform, arch, model = 'Windows', 'Win32', 'x86', ''
    # DevTools wants a plain language list; Chrome adds the ";q=" weights to the header itself.
    plain_langs = ",".join(plain_language_list(accept_language, locale))
    return {
        "userAgent": ua_str,
        "acceptLanguage": plain_langs,
        "platform": nav_platform,
        "userAgentMetadata": {
            "brands": brands, "fullVersionList": full_list,
            "fullVersion": c_full, "platform": os_name, "platformVersion": plat_ver, "architecture": arch,
            "model": model, "mobile": False, "bitness": "64", "wow64": False,
        },
    }


def _supervisor_enabled():
    return bool(websockets) and os.environ.get('GHOSTCORE_CDP_SUPERVISOR', '1').strip() != '0'


# JavaScript evaluated in every worker before it starts (natively through the DevTools supervisor, or prepended to blob
# workers by the extension when the supervisor is off).  It repeats, for worker scope, exactly what ghostcore_extension/
# inject.js does for pages: the unmasked WebGL strings, the WebGPU vendor/architecture, WorkerNavigator values, and the
# position-keyed pixel noise for OffscreenCanvas (getImageData, convertToBlob) and WebGL readPixels.  The noise function
# below must stay identical to pixelNoise() in inject.js: tests/test_pixel_noise_parity.py runs both and compares them.
_WORKER_SHIM = r"""(function () {
  try {
    var G = self, TOKEN = '__GC_SHIM__';
    var V = __VENDOR__, R = __RENDERER__, MEM = __MEM__, PLATFORM = __PLATFORM__, EXTRA = __EXTRA__, CANVAS = __CANVAS__, GPU = __GPU__, RTC_OFF = __RTC_OFF__;
    var natives = new WeakMap(), nativeToString = Function.prototype.toString;
    function clean(e) {
      try { if (e && typeof e.stack === 'string') Object.defineProperty(e, 'stack', { value: e.stack.split('\n').filter(function (l) { return l.indexOf(TOKEN) < 0; }).join('\n'), writable: true, configurable: true, enumerable: false }); } catch (x) {}
      return e;
    }
    function reg(fn, name, len) {
      try { Object.defineProperty(fn, 'name', { value: name, configurable: true }); Object.defineProperty(fn, 'length', { value: len, configurable: true }); } catch (x) {}
      natives.set(fn, name); return fn;
    }
    var tsw = { toString() { if (typeof this === 'function' && natives.has(this)) return 'function ' + natives.get(this) + '() { [native code] }'; try { return nativeToString.call(this); } catch (e) { throw clean(e); } } }.toString;
    reg(tsw, 'toString', 0);
    Object.defineProperty(Function.prototype, 'toString', { value: tsw, writable: true, configurable: true, enumerable: false });

    // Replace a method on a prototype with a native-looking one that still performs the original brand check.
    function wrapMethod(P, key, impl) {
      var d = P && Object.getOwnPropertyDescriptor(P, key);
      if (!d || typeof d.value !== 'function') return;
      var og = d.value, h = { [key]() { return impl.call(this, og, arguments); } };
      var nf = Object.getOwnPropertyDescriptor(h, key).value; reg(nf, key, og.length);
      Object.defineProperty(P, key, { value: nf, writable: d.writable, enumerable: d.enumerable, configurable: d.configurable });
    }
    function call(og, self, args) { try { return Reflect.apply(og, self, args); } catch (e) { throw clean(e); } }

    // A getter that keeps the native brand check and returns a fixed value (an empty string is a legal value here).
    function fixedGetter(P, key, value) {
      var d = P && Object.getOwnPropertyDescriptor(P, key);
      if (!d || !d.get || value === undefined || value === null) return;
      var og = d.get;
      if (Array.isArray(value)) value = Object.freeze(value.slice());
      var holder = { get [key]() { try { Reflect.apply(og, this, []); } catch (e) { throw clean(e); } return value; } };
      var ng = Object.getOwnPropertyDescriptor(holder, key).get; reg(ng, 'get ' + key, 0);
      Object.defineProperty(P, key, { get: ng, set: undefined, enumerable: d.enumerable, configurable: d.configurable });
    }

    // WorkerNavigator values DevTools cannot override natively (deviceMemory, platform) and, without DevTools, everything else.
    // Installed even when the browser currently reports the same value: a DevTools override can be dropped when a worker starts.
    var NP = G.WorkerNavigator && G.WorkerNavigator.prototype;
    function navGetter(key, value) { if (value === '') return; fixedGetter(NP, key, value); }
    navGetter('deviceMemory', MEM);
    navGetter('platform', PLATFORM);
    Object.keys(EXTRA || {}).forEach(function (k) { navGetter(k, EXTRA[k]); });

    // WebGL: only the two unmasked strings change, identical to what the page itself reports (limits, extensions and
    // precision are the real GPU's, in every context).
    ['WebGLRenderingContext', 'WebGL2RenderingContext'].forEach(function (cn) {
      var P = G[cn] && G[cn].prototype; if (!P) return;
      wrapMethod(P, 'getParameter', function (og, args) { var r = call(og, this, args); if (typeof r === 'string') { if (args[0] === 37445) return V; if (args[0] === 37446) return R; } return r; });
    });

    // WebGPU adapter info: vendor and architecture for the claimed GPU (device / description stay empty, as in Chrome).
    // When DevTools runs this shim the worker has not finished installing its WebGPU interfaces yet (GPUAdapterInfo is
    // still undefined, measured), so the patch is applied on the first read of navigator.gpu if it cannot be applied now.
    var gpuDone = false;
    function patchGpuInfo() {
      if (gpuDone || !GPU || !GPU.vendor) return;
      var IP = G.GPUAdapterInfo && G.GPUAdapterInfo.prototype; if (!IP) return;
      gpuDone = true;
      fixedGetter(IP, 'vendor', GPU.vendor);
      fixedGetter(IP, 'architecture', GPU.architecture || '');
    }
    patchGpuInfo();
    if (!gpuDone && GPU && GPU.vendor && NP) {
      var gd = Object.getOwnPropertyDescriptor(NP, 'gpu');
      if (gd && gd.get) {
        var gog = gd.get, gh = { get gpu() { var r; try { r = Reflect.apply(gog, this, []); } catch (e) { throw clean(e); } patchGpuInfo(); return r; } };
        var gng = Object.getOwnPropertyDescriptor(gh, 'gpu').get; reg(gng, 'get gpu', 0);
        Object.defineProperty(NP, 'gpu', { get: gng, set: gd.set, enumerable: gd.enumerable, configurable: gd.configurable });
      }
    }

    // Pixel noise inside OffscreenCanvas / WebGL (same position-keyed function as the page)
    if (CANVAS) {
      var cd = function (x) { return (x >= -1 && x <= 1) ? x : ((x % 3) - 1); };
      var rD = cd(CANVAS.r || 13), gD = cd(CANVAS.g || 17), bD = cd(CANVAS.b || 23), STRIDE = CANVAS.stride || 8;
      var SALT = (CANVAS.salt | 0), PHASE = (((CANVAS.phase | 0) % STRIDE) + STRIDE) % STRIDE, MIN_PIXELS = 64;
      var pixelNoise = function (x, y) {
        var h = Math.imul((((y & 0xFFFF) << 16) | (x & 0xFFFF)) ^ SALT, 0x9E3779B1);
        h ^= h >>> 15; h = Math.imul(h, 0x85EBCA6B); h ^= h >>> 13; h ^= h >>> 16;
        if (((h >>> 1) % STRIDE) !== PHASE) return 0;
        return (h & 1) ? 1 : -1;
      };
      var rich = function (d, w) { var n = d.length >> 2; w = (w | 0) > 0 ? (w | 0) : n; var rows = Math.floor(n / w), seen = {}, ns = 0, soft = 0; var key = function (o) { return ((d[o] << 24) | (d[o + 1] << 16) | (d[o + 2] << 8) | d[o + 3]) >>> 0; }; for (var i = 0, o = 0; i < n; i++, o += 4) { if (d[o + 3] === 0) continue; var k = key(o); if (ns < 8 && !seen[k]) { seen[k] = 1; ns++; } var x = i % w, y = (i / w) | 0; if ((x > 0 && x < w - 1 && k !== key(o - 4) && k !== key(o + 4)) || (y > 0 && y < rows - 1 && k !== key(o - 4 * w) && k !== key(o + 4 * w))) { if (++soft >= 8 && ns >= 8) return true; } } return soft >= 8 && ns >= 8; };
      var region = function (d, x0, y0, w, h, flipH) {
        for (var j = 0; j < h; j++) {
          var yy = flipH ? (flipH - 1 - (y0 + j)) : (y0 + j), o = j * w * 4;
          for (var i = 0; i < w; i++, o += 4) {
            if (d[o + 3] !== 255) continue;      // fully opaque pixels only: exact through premultiplied alpha, same as inject.js noiseRegion
            var s = pixelNoise(x0 + i, yy); if (s === 0) continue;
            d[o] = Math.max(0, Math.min(255, d[o] + rD * s)); d[o + 1] = Math.max(0, Math.min(255, d[o + 1] + gD * s)); d[o + 2] = Math.max(0, Math.min(255, d[o + 2] + bD * s));
          }
        }
      };
      var origin = function (s, size) { s = s | 0; size = size | 0; return size < 0 ? s + size : s; };

      var C2D = G.OffscreenCanvasRenderingContext2D && G.OffscreenCanvasRenderingContext2D.prototype;
      var origGetImageData = C2D && C2D.getImageData;
      wrapMethod(C2D, 'getImageData', function (og, args) {
        var res = call(og, this, args);
        try { if (res && res.data && Math.abs(args[2] * args[3]) >= MIN_PIXELS && rich(res.data, res.width)) region(res.data, origin(args[0], args[2]), origin(args[1], args[3]), res.width, res.height, 0); } catch (e) {}
        return res;
      });
      wrapMethod(G.OffscreenCanvas && G.OffscreenCanvas.prototype, 'convertToBlob', function (og, args) {
        try {
          var w = this.width, h = this.height;
          if (w * h >= MIN_PIXELS && origGetImageData) {
            var off = new G.OffscreenCanvas(w, h), c2 = off.getContext('2d');
            c2.drawImage(this, 0, 0);
            var id = origGetImageData.call(c2, 0, 0, w, h);
            if (rich(id.data, w)) { region(id.data, 0, 0, w, h, 0); c2.putImageData(id, 0, 0); return call(og, off, args); }
          }
        } catch (e) {}
        return call(og, this, args);
      });
      ['WebGLRenderingContext', 'WebGL2RenderingContext'].forEach(function (cn) {
        var P = G[cn] && G[cn].prototype; if (!P) return;
        wrapMethod(P, 'readPixels', function (og, args) {
          var res = call(og, this, args);
          try {
            var w = args[2] | 0, h = args[3] | 0, px = args[6];
            if (args[4] === 6408 && args[5] === 5121 && (px instanceof Uint8Array || px instanceof Uint8ClampedArray) && w > 0 && h > 0 && w * h >= MIN_PIXELS) {
              var off = args.length > 7 ? (args[7] >>> 0) : 0, view = px.subarray(off, off + w * h * 4);
              if (view.length >= w * h * 4 && rich(view, w)) region(view, args[0] | 0, args[1] | 0, w, h, this.drawingBufferHeight | 0);
            }
          } catch (e) {}
          return res;
        });
      });
    }
    // WebRTC switched off (profile mode "Disabled"): a worker has a few WebRTC names of its own (RTCDataChannel, RTCEncodedAudioFrame, ...);
    // a browser without WebRTC has none, and the page already lost its own (inject.js section 14), so the two must agree.
    if (RTC_OFF) {
      Object.getOwnPropertyNames(G).forEach(function (n) { if (/^(webkitRTC|RTC)/.test(n)) { try { delete G[n]; } catch (x) {} } });
    }
  } catch (e) {}
})();
//# sourceURL=__GC_SHIM__
"""


def build_worker_shim(memory_gb, webgl_vendor, webgl_renderer, nav_platform="", extra=None, canvas=None, rtc_off=False):
    mem = profile_rules.device_memory(memory_gb)       # callers pass the already limited value; a raw RAM size becomes a Chrome value
    token = 'gc' + hashlib.sha256(os.urandom(8)).hexdigest()[:10]
    gpu_vendor, gpu_arch = gpu_strings.webgpu_adapter(webgl_renderer)
    gpu = {"vendor": gpu_vendor, "architecture": gpu_arch} if gpu_vendor else None
    return (_WORKER_SHIM.replace('__GC_SHIM__', token).replace('__VENDOR__', json.dumps(webgl_vendor))
            .replace('__RENDERER__', json.dumps(webgl_renderer)).replace('__MEM__', str(mem))
            .replace('__PLATFORM__', json.dumps(nav_platform or '')).replace('__EXTRA__', json.dumps(extra or {}))
            .replace('__CANVAS__', json.dumps(canvas) if canvas else 'null').replace('__GPU__', json.dumps(gpu))
            .replace('__RTC_OFF__', 'true' if rtc_off else 'false'))


def _canvas_seed_dict(seed_str):
    return _canvas_dict(compute_profile_fingerprint_seeds(seed_str))


# Features an ordinary Chrome has switched on and the portable engine has compiled in but switched off.  GlobalPrivacyControlApi: without it
# navigator.globalPrivacyControl (value false, no Sec-GPC header) is missing, and the list of navigator's properties is one scanners compare.
ENGINE_FEATURES_ARG = '--enable-features=GlobalPrivacyControlApi'


def geolocation_override(geo, seed_str=""):
    """What Emulation.setGeolocationOverride gets for a launch, or None to leave the browser alone.
      None                               -> None: the browser's own location service (direct profiles that set nothing)
      {'unavailable': True} or bad data  -> {}: pages get "position unavailable", never this PC's real position
      {'lat', 'lng', 'source'}           -> those coordinates.  The accuracy is a steady value per profile: street level for coordinates
                                            typed in by hand, a few kilometres for a position that was only derived from an IP address."""
    if geo is None:
        return None
    try:
        lat, lng = float(geo['lat']), float(geo['lng'])
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return {}
    except (KeyError, TypeError, ValueError):
        return {}
    n = int(hashlib.sha256(('geo|' + str(seed_str)).encode('utf-8')).hexdigest()[:8], 16)
    accuracy = 18 + n % 48 if geo.get('source') == 'manual' else 1200 + n % 3600
    return {"latitude": lat, "longitude": lng, "accuracy": accuracy}


def build_cdp_settings(ua_str, width, height, webgl_vendor, webgl_renderer, cpu_cores, memory_gb, timezone_id="", locale="",
                       accept_language="", fingerprint_seed=None, profile_id="prof-1", start_url=None, screen=True, os_name=None, beyond_pc=False,
                       webrtc_off=False, languages_in_prefs=False, geolocation=None):
    """`geolocation`: see geolocation_override.
    `languages_in_prefs`: the profile's language list is already in the browser's own setting (apply_accept_languages wrote it), so the
    DevTools override does not carry acceptLanguage and Chrome keeps sending the header itself, in its own position (fix 22)."""
    tz = (timezone_id or '').strip()
    if tz == 'Asia/Calcutta':
        tz = 'Asia/Kolkata'
    cores, memory_gb = claimed_hardware(cpu_cores, memory_gb, beyond_pc)
    ua_override = build_ua_override_params(ua_str, webgl_vendor, webgl_renderer, accept_language, locale, fingerprint_seed, profile_id, os_name)
    if languages_in_prefs:
        ua_override = {k: v for k, v in ua_override.items() if k != "acceptLanguage"}
    settings = {
        "ua_override": ua_override,
        "timezone": tz if tz and tz != 'auto' else '',
        "locale": (locale or '').strip() if (locale or '').strip() != 'auto' else '',
        "cores": cores,
        "worker_shim": build_worker_shim(memory_gb, webgl_vendor, webgl_renderer, ua_override.get("platform", ""),
                                         canvas=_canvas_seed_dict(fingerprint_seed or profile_id), rtc_off=bool(webrtc_off)),
        "start_url": start_url,
    }
    geo = geolocation_override(geolocation, fingerprint_seed or profile_id)
    if geo is not None:
        settings["geolocation"] = geo
    if screen:
        css_w, css_h = claimed_screen(width, height)
        settings["screen"] = {"width": int(css_w), "height": int(css_h)}
    return settings


def sanitize_user_agent(ua, os_hint=""):
    """Keeps the Chrome version in the User-Agent in step with the installed Chromium (reduced UA format).  Windows only:
    an empty or non-Windows user agent becomes the Windows one."""
    major_v, full_v = get_installed_chromium_version()
    reduced_ver = f"{major_v}.0.0.0"
    win_ua = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{reduced_ver} Safari/537.36"
    if not ua or 'Windows NT' not in ua:
        return win_ua
    return re.sub(r'Chrome/(?:1[0-9]{2}|2[0-9]{2})\.[\d.]+', f'Chrome/{reduced_ver}', ua)


def resolve_user_data_dir(base_dir, profile_id, name):
    """Folder for one profile: '<id>_<name>' under base_dir. An existing folder of this profile wins, so renaming a
    profile keeps its cookies and logins instead of silently starting from an empty folder."""
    safe = "".join(c if c.isalnum() else "_" for c in (name or 'profile')).lower()
    exact = os.path.join(base_dir, f"{profile_id}_{safe}")
    if os.path.isdir(exact):
        return exact
    try:
        mine = sorted(e for e in os.listdir(base_dir)
                      if e.startswith(profile_id + '_') and os.path.isdir(os.path.join(base_dir, e)))
    except OSError:
        mine = []
    return os.path.join(base_dir, mine[0]) if mine else exact


_SUPERVISORS = {}


def stop_supervisor(port):
    """Tell the CDP supervisor of the browser on `port` to stop (used before a graceful close)."""
    try:
        sup = _SUPERVISORS.pop(int(port), None)
    except (TypeError, ValueError):
        return
    if sup is not None:
        try:
            sup.stop()
        except Exception:
            pass


def _write_proxy_auth_file(ext_dir, port, secret):
    """proxy_auth.js is read only by the extension's service worker (importScripts). It is not a content script and the
    extension exposes no web-accessible resources, so pages cannot see it. Written empty when no bridge password is in use."""
    path = os.path.join(ext_dir, 'proxy_auth.js')
    if port and secret:
        body = ("// Generated at launch. Credentials for the local proxy bridge.\n"
                "self.__GHOST_PROXY_AUTH = " + json.dumps({"host": "127.0.0.1", "port": int(port), "username": "ghostcore", "password": secret}) + ";\n")
    else:
        body = "// No bridge password for this launch.\n"
    try:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(body)
    except OSError as e:
        print(f"[Stealth Engine] Could not write proxy_auth.js: {e}", flush=True)


def _bridge_auth_enabled():
    return os.environ.get('GHOSTCORE_BRIDGE_AUTH', '1').strip() != '0'


def get_cdp_allowed_origins(port):
    """Origins allowed to open the DevTools websocket. Never '*': a web page could otherwise
    drive the browser. Clients that send no Origin header (this app) are unaffected."""
    custom = re.sub(r'[^A-Za-z0-9:/.,\[\]_-]', '', os.environ.get('GHOSTCORE_CDP_ORIGINS', ''))
    return custom or f'http://127.0.0.1:{port},http://localhost:{port}'


def resolve_proxy_geo(proxy_str, proxy_user="", proxy_pass=""):
    """Auto-sync timezone and locale for a proxy.  The lookup is asked THROUGH the proxy (geo_lookup.py), so it
    describes the exit address websites will see; only when that fails is the proxy's own address looked up directly.
    GHOSTCORE_GEO_LOOKUP=0 switches every lookup off (nothing leaves this machine)."""
    import urllib.request
    import json
    import socket
    if not proxy_str:
        return None, None, None
    if os.environ.get('GHOSTCORE_GEO_LOOKUP', '1').strip() == '0':
        return None, None, None
    try:
        hostport = proxy_str.split('://')[-1]
        proxy_ip, _, proxy_port = hostport.partition(':')
        data = None
        if proxy_port.strip().isdigit():
            try:
                import geo_lookup
                ptype = 'socks5' if 'socks' in proxy_str.lower() else 'http'
                data = geo_lookup.fetch_exit_geo_raw(ptype, proxy_ip, int(proxy_port), proxy_user, proxy_pass)
            except Exception:
                data = None
        if not (isinstance(data, dict) and data.get('success')):
            try:
                proxy_ip = socket.gethostbyname(proxy_ip)
            except Exception:
                pass
            req = urllib.request.Request(f'https://ipwho.is/{proxy_ip}', headers={'User-Agent': 'GhostCore/1.0'})
            res = urllib.request.urlopen(req, timeout=3)
            data = json.loads(res.read().decode())
        if not data.get('success'):
            return None, None, None

        tz = (data.get('timezone') or {}).get('id')
        if not (isinstance(tz, str) and re.match(r'^[A-Za-z]+(?:/[A-Za-z0-9_+\-]+){0,2}$', tz)):
            tz = None
        country = re.sub(r'[^A-Z]', '', str(data.get('country_code') or 'US').upper())[:2] or 'US'
        lang = f"en-{country}"
        if country == "FR": lang = "fr-FR"
        elif country == "DE": lang = "de-DE"
        elif country == "JP": lang = "ja-JP"
        elif country == "RU": lang = "ru-RU"
        elif country == "CN": lang = "zh-CN"
        elif country == "BR": lang = "pt-BR"
        elif country == "ES": lang = "es-ES"
        accept = f"{lang},{lang.split('-')[0]};q=0.9,en;q=0.8"
        return tz, lang, accept
    except Exception as e:
        print(f"[Geo-Sync] Failed to resolve IP geo: {e}")
        return None, None, None

def launch_stealth_profile(profile_id, name, width, height, useragent, proxy_str, port=9222, url="about:blank", webgl_vendor="Google Inc. (NVIDIA)", webgl_renderer="ANGLE (NVIDIA, NVIDIA GeForce RTX 3080 (0x00002206) Direct3D11 vs_5_0 ps_5_0, D3D11)", cpu_cores=8, memory_gb=16, proxy_user="", proxy_pass="", timezone_id="America/New_York", custom_extensions=None, fingerprint_seed=None, locale="", accept_language="", webrtc="Engine", os_name=None, beyond_pc=False, geolocation=None):
    useragent = sanitize_user_agent(useragent, name)
    # Older profiles / presets carry GPU strings without the PCI id and ", D3D11" that current Chrome always reports.
    try:
        import gpu_strings
        webgl_vendor, webgl_renderer, gpu_note = gpu_strings.normalize(webgl_vendor, webgl_renderer, useragent)
        if gpu_note:
            print(f"[Stealth Engine] WebGL GPU: {gpu_note}", flush=True)
    except Exception as e:
        print(f"[Stealth Engine] GPU string check skipped: {e}", flush=True)

    if proxy_str and (timezone_id == "auto" or locale == "auto"):
        print(f"[Stealth Engine] Auto-syncing Geo/Timezone for proxy: {proxy_str}...", flush=True)
        auto_tz, auto_loc, auto_al = resolve_proxy_geo(proxy_str, proxy_user, proxy_pass)
        if auto_tz: timezone_id = auto_tz
        if auto_loc: locale = auto_loc
        if auto_al: accept_language = auto_al

    print(f"[Stealth Engine] launch_stealth_profile called for: {name} (proxy={bool(proxy_str)}, tz={timezone_id}, seed={fingerprint_seed})", flush=True)

    user_data_dir = resolve_user_data_dir(PROFILES_DIR, profile_id, name)
    os.makedirs(user_data_dir, exist_ok=True)

    # Clean up old Singleton lockfiles if leftover from previous crashed Chrome instance
    for s_file in ['SingletonLock', 'SingletonCookie', 'SingletonSocket']:
        lockfile = os.path.join(user_data_dir, s_file)
        if os.path.exists(lockfile) or os.path.islink(lockfile):
            try:
                os.remove(lockfile)
            except Exception:
                pass

    # Prepare per-profile extension with unique fingerprint config
    ext_dir = prepare_profile_extension(
        profile_id=profile_id,
        user_data_dir=user_data_dir,
        webgl_vendor=webgl_vendor,
        webgl_renderer=webgl_renderer,
        cpu_cores=cpu_cores,
        memory_gb=memory_gb,
        timezone_id=timezone_id,
        width=width,
        height=height,
        useragent=useragent,
        fingerprint_seed=fingerprint_seed,
        locale=locale,
        accept_language=accept_language,
        webrtc=webrtc,
        os_name=os_name,
        beyond_pc=beyond_pc
    )

    languages_in_prefs = False
    # Configure search engine defaults in profile Preferences and database
    try:
        default_dir = os.path.join(user_data_dir, 'Default')
        os.makedirs(default_dir, exist_ok=True)
        pref_path = os.path.join(default_dir, 'Preferences')
        prefs = {}
        if os.path.exists(pref_path):
            try:
                with open(pref_path, 'r', encoding='utf-8') as pf:
                    prefs = json.load(pf)
            except Exception:
                prefs = {}
        if 'default_search_provider_data' not in prefs:
            prefs['default_search_provider_data'] = {}
        prefs['default_search_provider_data']['template_url_data'] = {
            "short_name": "Google",
            "keyword": "google.com",
            "url": "https://www.google.com/search?q={searchTerms}",
            "suggestions_url": "https://www.google.com/complete/search?output=chrome&q={searchTerms}",
            "favicon_url": "https://www.google.com/favicon.ico",
            "is_active": 1,
            "prepopulate_id": 1,
            "encoding": "UTF-8"
        }

        # Pre-enable Developer Mode so users can load unpacked external extensions smoothly
        if 'extensions' not in prefs or not isinstance(prefs.get('extensions'), dict):
            prefs['extensions'] = {}
        if 'ui' not in prefs['extensions'] or not isinstance(prefs['extensions'].get('ui'), dict):
            prefs['extensions']['ui'] = {}
        prefs['extensions']['ui']['developer_mode'] = True

        # Fix 22: the profile's languages go into the browser's own language setting (see apply_accept_languages).  Every launch writes it, so a
        # profile whose language was changed does not keep the old list.
        wrote_languages = apply_accept_languages(prefs, accept_language, locale)

        with open(pref_path, 'w', encoding='utf-8') as pf:
            json.dump(prefs, pf, indent=2)
        languages_in_prefs = wrote_languages

        import sqlite3
        web_data_path = os.path.join(default_dir, 'Web Data')
        if os.path.exists(web_data_path):
            conn = sqlite3.connect(web_data_path, timeout=2.0)
            c = conn.cursor()
            c.execute("""
                UPDATE keywords 
                SET short_name = 'Google',
                    keyword = 'google.com',
                    url = 'https://www.google.com/search?q={searchTerms}',
                    suggest_url = 'https://www.google.com/complete/search?output=chrome&q={searchTerms}',
                    favicon_url = 'https://www.google.com/favicon.ico'
                WHERE prepopulate_id = 1 OR short_name = 'No Search' OR url LIKE 'http://{searchTerms}%';
            """)
            conn.commit()
            conn.close()
    except Exception as e:
        print(f"[Stealth Engine] Note on search config: {e}", flush=True)

    # Build Chrome flags
    if port == 9222 or not port:
        import socket
        allocated = None
        preferred_ports = [9222] + list(range(9223, 9300))
        for p in preferred_ports:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.bind(('127.0.0.1', p))
                    allocated = p
                    break
            except OSError:
                continue
        port = allocated if allocated else 9222

    custom_exts = custom_extensions or []
    valid_custom_exts = []
    for e in custom_exts:
        resolved = resolve_and_unpack_extension(e, user_data_dir)
        if resolved and resolved not in valid_custom_exts:
            valid_custom_exts.append(resolved)
    all_exts = [ext_dir] + valid_custom_exts
    ext_list_str = ','.join(all_exts)

    chrome_args = [
        CHROME_EXEC,
        f'--user-data-dir={user_data_dir}',
        f'--remote-debugging-port={port}',
        f'--remote-allow-origins={get_cdp_allowed_origins(port)}',
        f'--window-size={claimed_screen(width, height)[0]},{claimed_screen(width, height)[1]}',
        f'--load-extension={ext_list_str}',
        '--extension-mime-request-handling=always-prompt-for-install',
        '--enable-extensions',
        '--silent-debugger-extension-api',
        '--no-first-run',
        '--no-default-browser-check',
        # Privacy: no background phoning home from the browser itself.
        '--disable-background-networking',
        '--disable-sync',
        '--disable-breakpad',
        '--disable-domain-reliability',
        '--no-pings',
        # sandboxed iframes stay in the page's renderer process so the native time zone / locale reaches them too
        '--disable-features=IsolateSandboxedIframes',
        ENGINE_FEATURES_ARG,
    ]

    if useragent:
        chrome_args.append(f'--user-agent={useragent}')
    if locale and locale.strip():
        chrome_args.append(f'--lang={locale.strip()}')

    active_bridge = None
    bridge_secret, local_px_port = '', 0
    # WebRTC: the launch policy is a native setting of the browser (see profile_rules.webrtc_args): a proxied profile never lets UDP
    # skip the proxy, a direct "Chrome" profile (label "Public IP only") works through the public address and shows no local one, "Engine" leaves the engine's own default.
    webrtc_mode = profile_rules.webrtc_mode(webrtc)
    webrtc_args = profile_rules.webrtc_args(webrtc_mode, bool(proxy_str))
    chrome_args.extend(webrtc_args)
    print(f"[Stealth Engine] WebRTC: mode {webrtc_mode}, launch switches {' '.join(webrtc_args) or '(none: the engine keeps its own default)'}", flush=True)
    if proxy_str:
        try:
            from proxy_bridge import start_local_proxy_tunnel
            ptype = 'SOCKS5' if 'socks' in proxy_str.lower() else 'HTTP'
            clean_str = proxy_str.split('://')[-1]
            host_parts = clean_str.split(':')
            px_ip = host_parts[0]
            px_port = host_parts[1]

            bridge_secret = secrets.token_urlsafe(24) if _bridge_auth_enabled() else ''
            active_bridge, local_px_port = start_local_proxy_tunnel(ptype, px_ip, px_port, proxy_user, proxy_pass, auth_token=bridge_secret)
            _write_proxy_auth_file(ext_dir, local_px_port, bridge_secret)
            chrome_args.append(f'--proxy-server=http://127.0.0.1:{local_px_port}')
            print(f"[Stealth Engine] Proxy Bridge active: 127.0.0.1:{local_px_port} -> {ptype} {px_ip}:{px_port}"
                  f"{' (protected by a per-launch password)' if bridge_secret else ''}", flush=True)
        except Exception as e:
            print(f"[Stealth Engine] Proxy Bridge error, falling back to direct: {e}", flush=True)
            _write_proxy_auth_file(ext_dir, 0, '')
            chrome_args.append(f'--proxy-server={proxy_str}')
    else:
        _write_proxy_auth_file(ext_dir, 0, '')
        chrome_args.append('--no-proxy-server')

    use_supervisor = _supervisor_enabled()
    supervisor_start_url = None
    if url:
        if isinstance(url, (list, tuple)):
            chrome_args.extend([u for u in url if u])
        elif use_supervisor and str(url) != 'about:blank':
            # Open blank, let the supervisor apply the native overrides, then navigate:
            # the first page never loads with the browser's real time zone / worker values.
            supervisor_start_url = str(url)
            chrome_args.append('about:blank')
        else:
            chrome_args.append(url)

    print(f"[Stealth Engine] Spawning Chrome: {CHROME_EXEC}", flush=True)
    chrome_env = os.environ.copy()
    if timezone_id and timezone_id.strip():
        eff_tz = timezone_id.strip()
        if eff_tz == 'Asia/Calcutta':
            eff_tz = 'Asia/Kolkata'
        chrome_env['TZ'] = eff_tz

    if sys.platform == 'win32':
        proc = subprocess.Popen(
            chrome_args,
            env=chrome_env,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        )
    else:
        proc = subprocess.Popen(chrome_args, env=chrome_env)

    supervisor = None
    if use_supervisor:
        try:
            from cdp_supervisor import CdpSupervisor
            cdp_settings = build_cdp_settings(useragent, width, height, webgl_vendor, webgl_renderer, cpu_cores, memory_gb,
                                              timezone_id, locale, accept_language, fingerprint_seed, profile_id,
                                              start_url=supervisor_start_url, os_name=os_name, beyond_pc=beyond_pc,
                                              webrtc_off=(webrtc_mode == 'Disabled'), languages_in_prefs=languages_in_prefs,
                                              geolocation=geolocation)
            if active_bridge is not None and bridge_secret:
                # second way to answer the bridge's login (the first is the extension): see CdpSupervisor
                cdp_settings["bridge_auth"] = {"host": "127.0.0.1", "port": int(local_px_port), "username": "ghostcore", "password": bridge_secret}
                cdp_settings["on_auth_ready"] = lambda b=active_bridge: b.mark_ready("devtools")
            supervisor = CdpSupervisor(port, cdp_settings, log=lambda m: print(m, flush=True)).start()
            _SUPERVISORS[int(port)] = supervisor
            print("[Stealth Engine] CDP supervisor started (native UA / time zone / locale / worker overrides on every tab).", flush=True)
        except Exception as e:
            print(f"[Stealth Engine] CDP supervisor could not start: {e}", flush=True)
            if supervisor_start_url:
                print(f"[Stealth Engine] Open {supervisor_start_url} manually - the tab was left blank.", flush=True)
    if supervisor is None:
        # There is no second engine any more (the old one-shot CDP injector was removed): without the supervisor only the
        # extension protects this profile.  The extension covers the page, iframes and workers, but the browser's NATIVE
        # user-agent metadata, time zone and locale are then the real ones.  Say so clearly instead of failing quietly.
        why = ("the 'websockets' Python package is not installed (pip install -r requirements.txt)" if not websockets
               else "it was switched off with GHOSTCORE_CDP_SUPERVISOR=0" if not use_supervisor else "it could not start (see above)")
        print(f"[Stealth Engine] WARNING: the CDP supervisor is not running because {why}. "
              f"Native time zone / locale / location / user-agent overrides are NOT applied to this profile.", flush=True)

    return proc.pid, port, active_bridge

if __name__ == '__main__':
    # Developer shortcut: python stealth_engine.py  -> launch one throw-away Windows profile
    launch_stealth_profile(
        profile_id="prof_windows_demo",
        name="Windows demo profile",
        width=1920,
        height=1080,
        useragent=sanitize_user_agent(""),
        proxy_str="",
        port=9231,
        url="about:blank",
        webgl_vendor="Google Inc. (NVIDIA)",
        webgl_renderer="ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)",
        cpu_cores=8,
        memory_gb=16
    )
