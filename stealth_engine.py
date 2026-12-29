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

import cdp_client
import cdp_pipe
import client_hints
import data_saver
import extension_library
import gpu_strings
import host_info
import profile_move
import profile_rules
import voices
from proxy_bridge import split_host_port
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

PROFILES_DIR = os.path.join(os.path.expanduser('~'), 'GhostCoreProfiles')
os.makedirs(PROFILES_DIR, exist_ok=True)

EXTENSION_TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ghostcore_extension')


class LaunchError(Exception):
    """A profile was not started, with the reason in words for the person."""


def compute_profile_fingerprint_seeds(seed_str):
    """The numbers behind a profile's canvas and audio noise, from its fingerprint seed (or its id): the same in every tab, frame and worker, always.
    One position in `canvasStride` is a candidate, `canvasPhase` says which, and the 32-bit salt decides position by position (inject.js, coverGraphics)."""
    hash_val = int(hashlib.sha256(str(seed_str).encode('utf-8')).hexdigest(), 16)
    stride = ((hash_val >> 24) % 3) + 1                # 1-3: the noise goes only to soft edges, and a small picture has few of them
    return {
        'canvasStride': stride,
        'canvasSalt': (hash_val >> 40) & 0xFFFFFFFF,
        'canvasPhase': (hash_val >> 72) % stride,
        'audioNoise': ((hash_val >> 32) % 9000000 + 1000000) / 1e14,   # 1e-8 .. 1e-7, about 9 million values
    }


def _canvas_dict(seeds, noise=True):
    """The canvas-noise parameters as one object, for the worker script; None: this PC's own picture, untouched (a profile without noise)."""
    return {"stride": seeds['canvasStride'], "salt": seeds['canvasSalt'], "phase": seeds['canvasPhase']} if noise else None


MAX_EXTENSION_BYTES = 300 * 1024 * 1024      # unpacked size and number of files a real extension stays far below; more is a "zip bomb"
MAX_EXTENSION_FILES = 20000


def _archive_folder(unpack_base, ext_path):
    """(folder for this archive, True when it already holds exactly this file).  Chrome derives an unpacked extension's id from its folder, and
    the extension's own data hangs on that id: an archive therefore keeps its folder for good, also after an update, and a second archive
    that happens to have the same file name gets its own one."""
    index_path = os.path.join(unpack_base, 'index.json')
    try:
        with open(index_path, 'r', encoding='utf-8') as f:
            index = json.load(f)
        index = index if isinstance(index, dict) else {}
    except (OSError, ValueError):
        index = {}
    st = os.stat(ext_path)
    source, stamp = os.path.normcase(os.path.abspath(ext_path)), [st.st_size, int(st.st_mtime)]
    name = next((n for n, r in index.items() if isinstance(r, dict) and r.get('source') == source), None)
    if name is None:
        name = "".join(c if c.isalnum() else "_" for c in os.path.splitext(os.path.basename(ext_path))[0])[:60] or 'extension'
        if name in index:
            name += '_' + hashlib.sha256(source.encode('utf-8')).hexdigest()[:8]
    target = os.path.join(unpack_base, name)
    current = isinstance(index.get(name), dict) and index[name].get('stamp') == stamp and os.path.isdir(target)
    index[name] = {'source': source, 'stamp': stamp}
    return target, current, lambda: _write_json(index_path, index)


def _write_json(path, value):
    """Whole or not at all: a crash in the middle never leaves half a file."""
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(value, f)                         # plain ASCII with \u escapes: also right for odd characters in a browser's own file
    os.replace(tmp, path)


def _unpack_archive(ext_path, user_data_dir):
    """Unpack a .crx (version 2 or 3) or .zip into the profile's folder and return where it is.  Raises ValueError / OSError / BadZipFile."""
    import io
    import zipfile
    with open(ext_path, 'rb') as f:
        header = f.read(16)
        if header.startswith(b'Cr24') and len(header) == 16:
            version, first = struct.unpack('<II', header[4:12])
            if version == 3:
                offset = 12 + first
            elif version == 2:
                offset = 16 + first + struct.unpack('<I', header[12:16])[0]
            else:
                raise ValueError(f'unknown CRX version {version}')
            f.seek(offset)
            source = io.BytesIO(f.read())
        elif header.startswith(b'PK'):
            source = ext_path
        else:
            raise ValueError('not a .crx or .zip archive')
    unpack_base = os.path.join(user_data_dir, 'unpacked_extensions')
    os.makedirs(unpack_base, exist_ok=True)
    target, current, remember = _archive_folder(unpack_base, ext_path)
    if current:
        return target
    fresh, old = target + '.new', target + '.old'
    for leftover in (fresh, old):
        shutil.rmtree(leftover, ignore_errors=True)
    with zipfile.ZipFile(source) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_EXTENSION_FILES or sum(i.file_size for i in infos) > MAX_EXTENSION_BYTES:
            raise ValueError('the archive unpacks to far more than an extension needs')
        zf.extractall(fresh)                       # zipfile removes "..", drive letters and leading slashes from the names
    if os.path.isdir(target):
        os.rename(target, old)
    os.rename(fresh, target)
    shutil.rmtree(old, ignore_errors=True)
    remember()
    return target


def resolve_and_unpack_extension(ext_path, user_data_dir):
    """The folder with manifest.json for an extension the person added: a folder (also one level down: dist, build ...), a .zip or a .crx.
    None when it cannot be used."""
    if not ext_path or not isinstance(ext_path, str):
        return None
    ext_path = ext_path.strip().strip('"')
    if not os.path.exists(ext_path):
        return None
    if os.path.isfile(ext_path):
        try:
            ext_path = _unpack_archive(ext_path, user_data_dir)
        except Exception as ex:
            print(f"[Stealth Engine] Extension archive {ext_path} cannot be used: {ex}", flush=True)
            return None
    if os.path.exists(os.path.join(ext_path, 'manifest.json')):
        return ext_path
    try:
        inside = sorted(e for e in os.listdir(ext_path) if os.path.isdir(os.path.join(ext_path, e)))
    except OSError:
        return None
    for sub in [d for d in ('dist', 'build', 'extension', 'src') if d in inside] + inside:
        if os.path.exists(os.path.join(ext_path, sub, 'manifest.json')):
            return os.path.join(ext_path, sub)
    return None


def on_the_network(path):
    """A path on another computer.  Not even looked at: Windows sends the account's name and password hash to a server as soon as a program asks
    whether something exists there, and a profile that came with a backup file may name any server."""
    return str(path or '').strip().strip('"').replace('/', '\\').startswith('\\\\')


library = None                                      # the extension library (extension_library.Library), set by the server


def _from_library(ref, user_data_dir, renew):
    """(folder, note) for "lib:<name>"."""
    ext_id = ref[len(extension_library.MARK):]
    try:
        found = library.put_into(ext_id, user_data_dir, renew) if library else None
        return found, None if found else f'The extension "{ext_id[:60]}" was not loaded: it is not in the library of this PC. Get it under "Extensions..." (the three dots at the top), or take it out of the profile.'
    except (OSError, shutil.Error) as e:
        return None, f'The extension "{ext_id[:60]}" was not loaded: it could not be copied into the profile ({getattr(e, "strerror", None) or e}).'


def usable_extensions(paths, user_data_dir, renew=True):
    """(folders for --load-extension, notes for the person about the ones that cannot be used).  `renew=False`: the browser of the profile is open, nothing under it is replaced."""
    good, notes = [], []
    for p in paths or []:
        if on_the_network(p):
            notes.append(f'The extension "{str(p)[:120]}" was not loaded: it is on another computer. Copy it to this PC and add it again.')
            continue
        if isinstance(p, str) and p.startswith(extension_library.MARK):
            found, note = _from_library(p, user_data_dir, renew)
            if note:
                notes.append(note)
                continue
        else:
            found = resolve_and_unpack_extension(p, user_data_dir)
        if not found:
            notes.append(f'The extension "{os.path.basename(str(p).rstrip(chr(92) + "/")) or p}" was not loaded: no usable extension at that place.')
        elif ',' in found:                          # Chrome separates the folders with commas and knows no way to write one
            notes.append(f'The extension in "{found}" was not loaded: its folder name contains a comma, which the browser cannot take.')
        elif found not in good:
            good.append(found)
    return good, notes


WRITTEN_AT_LAUNCH = ('config.js', 'proxy_auth.js', 'inject.js')      # files of the extension that GhostCore writes itself


SAVER_FILE = 'saver_rules.json'


def _copy_extension(ext_dir, offered=(), leave_out=()):
    """The page protection's files, fresh from the program's folder.  `offered`: the voices for reading aloud it has to offer (voices.for_profile); `leave_out`: the rules for what is not loaded (data_saver.rules).  A file that cannot be copied stops the launch: with an old or missing page script the
    profile would show this PC.  Files that no longer belong to the extension are removed."""
    os.makedirs(ext_dir, exist_ok=True)
    wanted = os.listdir(EXTENSION_TEMPLATE_DIR)
    try:
        for item in wanted:
            src, dst = os.path.join(EXTENSION_TEMPLATE_DIR, item), os.path.join(ext_dir, item)
            if os.path.isdir(src):
                shutil.copytree(src, dst, dirs_exist_ok=True)
            elif item not in WRITTEN_AT_LAUNCH or (item != 'inject.js' and not os.path.exists(dst)):
                shutil.copy2(src, dst)
    except (OSError, shutil.Error) as e:
        raise LaunchError(f"The page protection could not be copied into the profile's folder ({e}). Nothing was started.") from e
    for item in os.listdir(ext_dir):
        if item not in wanted and os.path.isfile(os.path.join(ext_dir, item)):
            try:
                os.unlink(os.path.join(ext_dir, item))
            except OSError:
                pass
    if leave_out:
        # Header rules an older version of this extension has stored in the profile must not come back to life with the permission these rules need.
        for own in profile_move.extension_ids(ext_dir):
            shutil.rmtree(os.path.join(os.path.dirname(ext_dir), 'Default', 'DNR Extension Rules', own), ignore_errors=True)
        _write_extension_file(ext_dir, SAVER_FILE, json.dumps(leave_out))
    _renew_version(ext_dir, offered, bool(leave_out))


def _renew_version(ext_dir, offered=(), saves=False):
    """Make the browser take the extension's files of THIS start.  It stores the service worker of an extension, with every file that one reads, at the first start and goes on
    using that copy as long as the extension's version and the worker's file name are the same.  So from the second start on, the worker had the bridge password of the first
    one: it never reported in, the first page waited three seconds for it, and tabs opened by a script did not load.  Its code was the one from the first start as well,
    whatever a newer GhostCore had put into the folder."""
    try:
        with open(os.path.join(ext_dir, 'manifest.json'), encoding='utf-8') as f:
            manifest = json.load(f)
        own, worker = str(manifest['version']), str(manifest['background']['service_worker'])
        stamp = int(time.time() * 1000) - 1577836800000                                      # milliseconds since 2020; a part of a version number ends at 65535
        manifest['version'] = '.'.join([own.split('.')[0]] + [str(stamp >> bits & 0xFFFF) for bits in (32, 16, 0)])
        manifest['version_name'] = own                                                       # what chrome://extensions shows
        manifest['background']['service_worker'] = f'{stamp}_{worker}'
        manifest['tts_engine'] = voices.manifest_entry(offered)
        if saves:                                                                            # (only a profile that leaves something out has the permission for it)
            manifest['permissions'].append('declarativeNetRequest')
            manifest['declarative_net_request'] = {'rule_resources': [{'id': 'saver', 'enabled': True, 'path': SAVER_FILE}]}
        with open(os.path.join(ext_dir, worker), encoding='utf-8') as f:
            code = f.read()
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise LaunchError(f"The page protection's own files cannot be read ({e}). Nothing was started.") from e
    _write_extension_file(ext_dir, f'{stamp}_{worker}', code)
    _write_extension_file(ext_dir, 'manifest.json', json.dumps(manifest, indent=2))


def _worker_of(ext_dir):
    """The file name the extension's service worker has at this start."""
    with open(os.path.join(ext_dir, 'manifest.json'), encoding='utf-8') as f:
        return json.load(f)['background']['service_worker']


def prepare_profile_extension(profile_id, user_data_dir, webgl_vendor, webgl_renderer, cpu_cores, memory_gb, timezone_id="", width=1920, height=1080, useragent="", fingerprint_seed=None, locale="", accept_language="", webrtc="Engine", cdp_workers=None, os_name=None, beyond_pc=False, proxied=False, saver=None, noise=True):
    """Create this profile's own copy of the extension with its settings (config.js); returns the folder."""
    ext_dir = os.path.join(user_data_dir, 'ghostcore_ext')
    webgpu_vendor, webgpu_arch = gpu_strings.webgpu_adapter(webgl_renderer)
    seed_str = fingerprint_seed or profile_id
    seeds = compute_profile_fingerprint_seeds(seed_str)
    major_v, full_v = get_installed_chromium_version()

    # Workers: with the DevTools supervisor every worker gets its script natively; without it the page script has to
    # put a copy in front of the blob workers a page creates.
    use_cdp_workers = _supervisor_enabled() if cdp_workers is None else bool(cdp_workers)
    threads, dev_mem = claimed_hardware(cpu_cores, memory_gb, beyond_pc)
    css_w, css_h = claimed_screen(width, height)
    inset_w, inset_h = host_info.avail_inset(os_name or (_host(limits=False) or {}).get('os') or 'Windows 10', _host(limits=False))
    ua_override = build_ua_override_params(useragent or '', webgl_vendor, webgl_renderer, accept_language, locale, fingerprint_seed, profile_id, os_name)
    languages = [l for l in ua_override.get('acceptLanguage', '').split(',') if l]
    offered, shown = voices.for_profile(languages[0] if languages else locale, host_info.installed_voices())
    _copy_extension(ext_dir, offered, data_saver.rules(saver))
    ua_meta = ua_override.get('userAgentMetadata', {})
    mode = profile_rules.webrtc_mode(webrtc)
    worker_script = '' if use_cdp_workers else build_worker_shim(
        dev_mem, webgl_vendor, webgl_renderer, ua_override.get('platform', ''),
        extra={"hardwareConcurrency": threads, "userAgent": useragent or '', "appVersion": re.sub(r'^Mozilla/', '', useragent or ''),
               "languages": languages, "language": languages[0] if languages else ''},
        canvas=_canvas_dict(seeds, noise), rtc_off=mode == 'Disabled')

    _write_extension_file(ext_dir, 'inject.js', page_script(with_devtools=use_cdp_workers, with_voices=bool(shown)))
    write_profile_config(ext_dir, {
        'profileId': profile_id,
        'seedKey': hashlib.sha256(str(seed_str).encode('utf-8')).hexdigest()[:16],     # battery state and audio positions: a new fingerprint changes them too
        'userAgent': useragent,
        'chromeMajorVersion': major_v,
        'chromeFullVersion': full_v,
        'uaBrands': ua_meta.get('brands', []),
        'uaFullVersionList': ua_meta.get('fullVersionList', []),
        'uaPlatformVersion': ua_meta.get('platformVersion', '10.0.0'),
        'width': int(css_w),                           # the screen a page sees, in CSS pixels: the claimed panel divided by this PC's real Windows scale
        'height': int(css_h),
        'availInsetW': int(inset_w),                   # screen.width - availWidth, screen.height - availHeight: the taskbar (the real one on this PC's own system)
        'availInsetH': int(inset_h),
        **({k: seeds[k] for k in ('canvasStride', 'canvasSalt', 'canvasPhase', 'audioNoise')} if noise else {}),        # without them inject.js leaves canvas and sound alone
        'webglVendor': webgl_vendor,
        'webglRenderer': webgl_renderer,
        'webgpuVendor': webgpu_vendor,
        'webgpuArch': webgpu_arch,
        'cpuCores': int(threads),                      # what navigator.hardwareConcurrency reports: the claimed thread count, never more than this PC has
        'memoryGb': int(dev_mem),                      # what navigator.deviceMemory reports: this PC's own value (the Device-Memory header is the real one)
        'machineClass': machine_class(webgl_vendor, webgl_renderer),       # 'laptop' or 'desktop', from the claimed GPU: decides what the battery says
        'timezone': timezone_id,
        'locale': languages[0] if languages else (locale or ''),
        'languages': languages,
        'voices': shown,                               # the Windows voices a page may see, when this PC's own do not fit the language; else None (voices.py)
        'webrtc': mode,
        'proxied': bool(proxied),                      # only shown in the extension's own window
        'cdpWorkers': bool(use_cdp_workers),
        'workerShim': worker_script,
        'searchUrl': GOOGLE_SEARCH['url'],             # for words typed into the address bar while the engine has no search engine of its own (background.js)
    })

    print(f"[Stealth Engine] Extension prepared for {profile_id}:", flush=True)
    print(f"  WebGL: {webgl_vendor} / {webgl_renderer}", flush=True)
    print(f"  Hardware: {threads} threads, reports {dev_mem} GB RAM (profile claims {cpu_cores} threads, {memory_gb} GB)", flush=True)
    print(f"  Timezone: {timezone_id}", flush=True)

    return ext_dir


def write_profile_config(ext_dir, config):
    """config.js: the profile's settings for the page script (which deletes them before the page runs), the service worker and the extension's window."""
    text = ("// Written by GhostCore at every start of this profile.\n"
            "(function () {\n"
            "  const cfg = " + json.dumps(config, indent=2).replace('\n', '\n  ') + ";\n"
            "  const name = typeof window === 'undefined' ? '__GHOST_CONFIG' : '__ghost_tmp_cfg__';\n"
            "  Object.defineProperty(self, name, { value: cfg, configurable: true, writable: true, enumerable: false });\n"
            "})();\n")
    _write_extension_file(ext_dir, 'config.js', text)


def _write_extension_file(ext_dir, name, text):
    path = os.path.join(ext_dir, name)
    try:
        with open(path + '.tmp', 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        os.replace(path + '.tmp', path)
    except OSError as e:
        raise LaunchError(f"The page protection could not be written into the profile's folder ({name}: {e}). Nothing was started.") from e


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


def _supervisor_enabled(port=None):
    """`port`: this browser is reached over a DevTools port, which takes the 'websockets' package (a private line does not)."""
    return (bool(websockets) or port is None) and os.environ.get('GHOSTCORE_CDP_SUPERVISOR', '1').strip() != '0'


# JavaScript that every worker gets before it starts (natively through the DevTools supervisor, or put in front of blob workers by the page script when the
# supervisor is off).  The tools and everything about canvas and WebGL are the page script's own lines (__SHARED__, see shared_script), so a page and its
# workers cannot drift apart; only what a worker has of its own is written here.
_WORKER_SHIM = r"""(function () {
  try {
    const OWN = '__TOKEN__', fail = () => {};
__SHARED__
    const claim = __CLAIM__, gpu = __GPU__;
    realm = self;
    GETTER.gpu = f => getterIn({ get gpu/*far*/() { return f(this); } }, 'gpu');

    // What DevTools cannot set in a worker (deviceMemory, platform) and, without DevTools, everything else.  Installed even when the browser already says the
    // same: a DevTools override can be dropped while a worker starts.
    const P = self.WorkerNavigator && self.WorkerNavigator.prototype;
    for (const key in claim) fixedGetter(P, key, Array.isArray(claim[key]) ? Object.freeze(claim[key]) : claim[key]);

    coverGraphics(self, __CANVAS__, gpu, 0);

    // WebGPU names the same GPU as WebGL.  When DevTools runs this script the worker has not installed its WebGPU interfaces yet, so it is done on the first read of
    // navigator.gpu if it cannot be done now.
    let gpuDone = !gpu.adapter;
    const nameAdapter = () => {
      const A = self.GPUAdapterInfo && self.GPUAdapterInfo.prototype;
      if (gpuDone || !A) return;
      gpuDone = true;
      realm = self;
      fixedGetter(A, 'vendor', gpu.adapter.vendor);
      fixedGetter(A, 'architecture', gpu.adapter.architecture);
    };
    nameAdapter();
    if (!gpuDone) hookGetter(P, 'gpu', value => { nameAdapter(); return value; });

    // WebRTC mode "Disabled": a worker has a few WebRTC names of its own (RTCDataChannel ...); the page has lost its own, and the two must agree.
    if (__RTC_OFF__) for (const name of Object.getOwnPropertyNames(self)) if (/^(webkitRTC|RTC)/.test(name)) { try { delete self[name]; } catch (e) {} }
  } catch (e) {}
})();
//# sourceURL=__TOKEN__
"""


# V8 notes down how far a function's bracket is from its name in 16 bits.  For a function where that does not fit it prints "function name() { [native code] }", everywhere:
# in toString, from another frame, in error messages.  inject.js explains why its functions need that (METHOD); /*far*/ marks the places.
FAR = ' ' * 65536


def page_script(with_devtools=True, with_voices=False):
    """ghostcore_extension/inject.js the way a profile gets it.  with_devtools: the DevTools supervisor is on, so the functions that stand in for it are left out.
    with_voices: this PC's voices for reading aloud have to be left out of the list (only then the two functions for that are in it)."""
    with open(os.path.join(EXTENSION_TEMPLATE_DIR, 'inject.js'), encoding='utf-8') as f:
        text = f.read()
    if with_devtools:
        text = '\n'.join(line for line in text.split('\n') if not ('/*far*/' in line and line.endswith('// without DevTools')))
    if not with_voices:
        text = '\n'.join(line for line in text.split('\n') if not ('/*far*/' in line and line.endswith('// for voices')))
    return text.replace('/*far*/', FAR)


def evaluated_worker_shim(shim):
    """The worker script as one short expression for DevTools.  The worker makes the long spaces itself: sent over the wire they would be a megabyte per worker, and a
    service worker runs while it waits for them.  (DevTools may evaluate text in a worker whatever the site's policy says.)"""
    return "(0, eval)(%s.split('/*far*/').join(' '.repeat(%d)))" % (json.dumps(shim), len(FAR))


def shared_script():
    """The lines of ghostcore_extension/inject.js that workers run as well, without the comment lines."""
    with open(os.path.join(EXTENSION_TEMPLATE_DIR, 'inject.js'), encoding='utf-8') as f:
        text = f.read()
    start, end = text.index('  // >>> shared with workers'), text.index('  // <<< shared with workers')
    return '\n'.join('  ' + line for line in text[start:end].split('\n') if line.strip() and not line.lstrip().startswith('//'))


def build_worker_shim(memory_gb, webgl_vendor, webgl_renderer, nav_platform="", extra=None, canvas=None, rtc_off=False):
    """The worker script with its /*far*/ marks: evaluated_worker_shim (DevTools) or the page script (blob workers without DevTools) puts the spaces in."""
    vendor, architecture = gpu_strings.webgpu_adapter(webgl_renderer)
    claim = {'deviceMemory': profile_rules.device_memory(memory_gb),     # callers pass the already limited value; a raw RAM size becomes a Chrome value
             'platform': nav_platform or '', **(extra or {})}
    shared = [line for line in shared_script().split('\n') if not ('/*far*/' in line and line.endswith('// without DevTools') and line.split(':')[0].strip() not in claim)]
    values = {
        'TOKEN': 'gc' + secrets.token_hex(5),                            # how the script's own lines look in an error stack
        'SHARED': '\n'.join(shared),
        'CLAIM': json.dumps({k: v for k, v in claim.items() if v not in ('', None, [])}),
        'GPU': json.dumps({'vendor': webgl_vendor, 'renderer': webgl_renderer, 'adapter': {'vendor': vendor, 'architecture': architecture or ''} if vendor else None}),
        'CANVAS': json.dumps(canvas) if canvas else 'null',
        'RTC_OFF': 'true' if rtc_off else 'false',
    }
    return re.sub(r'__(TOKEN|SHARED|CLAIM|GPU|CANVAS|RTC_OFF)__', lambda m: values[m.group(1)], _WORKER_SHIM)


def _canvas_seed_dict(seed_str, noise=True):
    return _canvas_dict(compute_profile_fingerprint_seeds(seed_str), noise)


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
                       webrtc_off=False, languages_in_prefs=False, geolocation=None, noise=True):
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
        "worker_shim": evaluated_worker_shim(build_worker_shim(memory_gb, webgl_vendor, webgl_renderer, ua_override.get("platform", ""),
                                         canvas=_canvas_seed_dict(fingerprint_seed or profile_id, noise), rtc_off=bool(webrtc_off))),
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


OWNER_FILE = 'ghostcore_profile.json'


def folder_owner(path):
    """The profile id a browser folder was made for, or None when it does not say (folders from before this file existed)."""
    try:
        with open(os.path.join(path, OWNER_FILE), 'r', encoding='utf-8') as f:
            owner = json.load(f).get('id')
        return owner if isinstance(owner, str) and owner else None
    except (OSError, ValueError, AttributeError):
        return None


def remember_folder_owner(path, profile_id):
    if folder_owner(path) != profile_id:
        try:
            _write_json(os.path.join(path, OWNER_FILE), {'id': profile_id})
        except OSError:
            pass


def resolve_user_data_dir(base_dir, profile_id, name):
    """Folder for one profile: '<id>_<name>' under base_dir. An existing folder of this profile wins, so renaming a
    profile keeps its cookies and logins instead of silently starting from an empty folder."""
    safe = "".join(c if c.isalnum() else "_" for c in (name or 'profile')).lower()
    exact = os.path.join(base_dir, f"{profile_id}_{safe}")
    if os.path.isdir(exact) and folder_owner(exact) in (None, profile_id):
        return exact
    try:
        mine = sorted(e for e in os.listdir(base_dir)
                      if e.startswith(profile_id + '_') and os.path.isdir(os.path.join(base_dir, e)))
    except OSError:
        mine = []
    # The id 'a' also fits the folder 'a_b_name' of a profile called 'a_b': the file in the folder says whose it is.
    owners = {e: folder_owner(os.path.join(base_dir, e)) for e in mine}
    for wanted in (profile_id, None):
        found = next((e for e in mine if owners[e] == wanted), None)
        if found:
            return os.path.join(base_dir, found)
    return os.path.join(base_dir, f"{profile_id}_{safe[:48]}")          # a very long name would run into Windows' path length limit


_SUPERVISORS = {}


def supervisor_status(where):
    """(state, reason) of the DevTools supervisor of a browser (`where`: its private line or its port): connecting / active / ended / failed, or off."""
    sup = _SUPERVISORS.get(where)
    return (getattr(sup, 'state', 'active'), getattr(sup, 'reason', '')) if sup is not None else ('off', '')


def stop_supervisor(where):
    """Tell the DevTools supervisor of a browser to stop (used before a graceful close)."""
    sup = _SUPERVISORS.pop(where, None)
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


def clear_stale_locks(user_data_dir):
    """Linux / macOS: remove the lock a crashed browser left behind, never the lock of one that is still running."""
    lock = os.path.join(user_data_dir, 'SingletonLock')
    try:
        owner = os.readlink(lock).rsplit('-', 1)[-1]
        if owner.isdigit() and cdp_client.pid_alive(int(owner)):
            return
    except OSError:
        pass
    for name in ('SingletonLock', 'SingletonCookie', 'SingletonSocket'):
        try:
            os.remove(os.path.join(user_data_dir, name))
        except OSError:
            pass


GOOGLE_SEARCH = {
    "short_name": "Google",
    "keyword": "google.com",
    "url": "https://www.google.com/search?q={searchTerms}",
    "suggestions_url": "https://www.google.com/complete/search?output=chrome&q={searchTerms}",
    "favicon_url": "https://www.google.com/favicon.ico",
    "is_active": 1,
    "prepopulate_id": 1,
    "encoding": "UTF-8"
}


def _no_search_engine(template):
    """Ungoogled Chromium starts with a "No Search" entry; any engine the person chose in the browser's settings stays."""
    return not isinstance(template, dict) or not template.get('url') or template.get('short_name') == 'No Search' \
        or str(template.get('url')).startswith('http://{searchTerms}')


def prepare_preferences(user_data_dir, accept_language='', locale='', notes=None):
    """Write what GhostCore needs into the browser's own settings file (Default/Preferences): the profile's languages, a search engine when there
    is none, developer mode for unpacked extensions, no incognito windows.  Everything else in the file stays.  Returns True when the languages are in there."""
    notes = notes if notes is not None else []
    default_dir = os.path.join(user_data_dir, 'Default')
    pref_path = os.path.join(default_dir, 'Preferences')
    prefs = {}
    try:
        os.makedirs(default_dir, exist_ok=True)
        with open(pref_path, 'rb') as pf:
            raw = pf.read()
        try:
            prefs = json.loads(raw.decode('utf-8'))
            if not isinstance(prefs, dict):
                raise ValueError('not an object')
        except ValueError:                          # damaged: the browser itself would start with fresh settings too.  Keep a copy.
            prefs = {}
            with open(pref_path + '.damaged', 'wb') as f:
                f.write(raw)
            notes.append("The browser's settings file of this profile was damaged; a copy is kept as Preferences.damaged and the settings start fresh.")
    except FileNotFoundError:
        pass
    except OSError as e:                            # there, but not readable right now: never replace it with an almost empty one
        print(f"[Stealth Engine] The browser's settings could not be read ({e}); they were left alone.", flush=True)
        notes.append("The browser's settings file could not be read, so it was left alone (the profile's languages are sent another way).")
        return False
    if not isinstance(prefs.get('default_search_provider_data'), dict):
        prefs['default_search_provider_data'] = {}
    if _no_search_engine(prefs['default_search_provider_data'].get('template_url_data')):
        prefs['default_search_provider_data']['template_url_data'] = dict(GOOGLE_SEARCH)
    # Pre-enable Developer Mode so users can load unpacked external extensions smoothly
    if not isinstance(prefs.get('extensions'), dict):
        prefs['extensions'] = {}
    if not isinstance(prefs['extensions'].get('ui'), dict):
        prefs['extensions']['ui'] = {}
    prefs['extensions']['ui']['developer_mode'] = True
    # The browser loads no extension into an incognito window, so pages there saw this PC's own graphics card and canvas next to the profile's other values.
    if not isinstance(prefs.get('incognito'), dict):
        prefs['incognito'] = {}
    prefs['incognito']['mode_availability'] = 1
    # Fix 22: the profile's languages go into the browser's own language setting (see apply_accept_languages).  Every launch writes it, so a
    # profile whose language was changed does not keep the old list.
    wrote_languages = apply_accept_languages(prefs, accept_language, locale)
    try:
        _write_json(pref_path, prefs)
    except OSError as e:
        print(f"[Stealth Engine] The browser's settings could not be written: {e}", flush=True)
        return False
    try:                                            # the same for the list of search engines (a small database)
        import sqlite3
        web_data_path = os.path.join(default_dir, 'Web Data')
        if os.path.exists(web_data_path):
            conn = sqlite3.connect(web_data_path, timeout=2.0)
            try:
                conn.execute("""UPDATE keywords SET short_name = ?, keyword = ?, url = ?, suggest_url = ?, favicon_url = ?
                                WHERE short_name = 'No Search' OR url LIKE 'http://{searchTerms}%'""",
                             tuple(GOOGLE_SEARCH[k] for k in ('short_name', 'keyword', 'url', 'suggestions_url', 'favicon_url')))
                conn.commit()
            finally:
                conn.close()
    except Exception as e:
        print(f"[Stealth Engine] Note on search config: {e}", flush=True)
    return wrote_languages


# What the cache of one profile may take on the disk.  (Chrome's own limit grows with the free space; with fifty profiles that would be a lot.)
CACHE_BYTES = 256 * 1024 * 1024


def empty_cache(user_data_dir):
    """Delete what the browser keeps of the pages it loaded.  Only that: never cookies, extensions or the storage of websites."""
    for name in ('Cache', 'Code Cache'):
        shutil.rmtree(os.path.join(user_data_dir, 'Default', name), ignore_errors=True)


def bridge_type_of(proxy_str):
    """The bridge's name for the type in 'socks5://host:port'."""
    import geo_lookup
    return geo_lookup.bridge_type(proxy_str.split('://', 1)[0] if '://' in proxy_str else 'http')


def browser_environment(timezone_id=''):
    """The environment of the browser process.  GhostCore's own variables (they can hold the access token) are not passed on: a program
    started from the browser, or a crash report, would see them."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GHOSTCORE_')}
    tz = (timezone_id or '').strip()
    if tz:
        env['TZ'] = 'Asia/Kolkata' if tz == 'Asia/Calcutta' else tz
    return env


def starts_itself_again():
    """Is GhostCore running "as administrator"?  Then Chromium starts itself a second time with normal rights, and that second one does not have the private line."""
    if sys.platform != 'win32':
        return False
    try:
        import ctypes
        from ctypes import wintypes
        token, kind, size = wintypes.HANDLE(), wintypes.DWORD(), wintypes.DWORD()
        if not ctypes.windll.advapi32.OpenProcessToken(wintypes.HANDLE(-1), 0x0008, ctypes.byref(token)):              # this process, TOKEN_QUERY
            return False
        try:
            known = ctypes.windll.advapi32.GetTokenInformation(token, 18, ctypes.byref(kind), ctypes.sizeof(kind), ctypes.byref(size))     # TokenElevationType
            return bool(known) and kind.value == 2                                                                       # TokenElevationTypeFull
        finally:
            ctypes.windll.kernel32.CloseHandle(token)
    except (OSError, AttributeError):
        return False


# Names on this PC itself; everything else is a name for the proxy to look up.
_OWN_NAMES = ('localhost', '*.localhost', '127.*', '::1', '[::1]')


def bridge_switches(local_port):
    """What the browser of a profile with a proxy is told about its connection."""
    return [f'--proxy-server=http://127.0.0.1:{local_port}',
            # Every page comes from the bridge, which is an address of this PC.  Chromium therefore took all of them for local pages, and local pages may talk to the programs
            # on this PC without the question it asks for pages from the internet (found 28 Dec 2026).  They are from the internet:
            f'--ip-address-space-overrides=127.0.0.1:{local_port}=public',
            # The proxy looks up names, never this PC.  Web pages could still make the browser do it with the address of a call server (WebRTC, turn:name?transport=tcp), and
            # the owner of that name then saw this PC's own provider.  With no answer here the browser hands the name to the proxy, so the call works all the same.
            '--host-resolver-rules=' + ' , '.join(['MAP * ^NOTFOUND'] + [f'EXCLUDE {name}' for name in _OWN_NAMES])]


def ignores_load_extension(chrome_path):
    """Google's own Chrome no longer takes --load-extension (since version 137), so the page protection cannot be loaded into it."""
    return str(chrome_path or '').replace('/', '\\').lower().endswith('\\google\\chrome\\application\\chrome.exe')


WINDOW_SECONDS = 30          # how long a browser that answers may take for its first window


def launch_stealth_profile(profile_id, name, width, height, useragent, proxy_str, port=None, url="about:blank", webgl_vendor="Google Inc. (NVIDIA)", webgl_renderer="ANGLE (NVIDIA, NVIDIA GeForce RTX 3080 (0x00002206) Direct3D11 vs_5_0 ps_5_0, D3D11)", cpu_cores=8, memory_gb=16, proxy_user="", proxy_pass="", timezone_id="America/New_York", custom_extensions=None, fingerprint_seed=None, locale="", accept_language="", webrtc="Engine", os_name=None, beyond_pc=False, geolocation=None, port_reserved=False, wait=False, details=None, keep_cache=True, private_network=False, tls_only=False, saver=None, noise=True, engine=None, profiles_dir=None, more_switches=(), keep_open=True):
    """Start the browser of one profile; returns (process id, DevTools port or None, proxy bridge or None).
    `port`: open this DevTools port (or the next free one), so that other programs on this PC can drive the browser.  None, the rule: no port; GhostCore has a private
    line to the browser (cdp_pipe), which is in details['where'].
    `keep_cache`: False empties the browser's cache first (pictures, scripts ...); cookies and logins are not part of it.
    `port_reserved`: the caller holds `port` (cdp_client.reserve_port) and gives it back itself.
    `private_network`: the proxy leads into a private network and pages may use it; `tls_only`: an HTTPS proxy that is used encrypted or not at all (see ProxyBridge).
    `saver`: what the profile leaves out to save traffic (data_saver.py).  `noise`: False shows websites this PC's own canvas and sound, without the profile's noise.
    `engine`: another browser program than CHROME_EXEC (firewall.direct_engine).
    `profiles_dir`, `more_switches`, `keep_open`: for a check of the profile (profile_check.py), which must not touch its folder: another place for that folder, more launch
    switches, and whether the window may stay open when GhostCore ends.
    `wait`: come back only when the browser has its window; when it never gets there, everything is cleaned up and LaunchError says why.
    `details`: a dict that gets what else is worth knowing: where (line or port) and pid (both as soon as there is a browser), notes (for the person), ws_path, user_data_dir, bridge_port, settings, proxy."""
    details = {} if details is None else details
    notes = details.setdefault('notes', [])
    useragent = sanitize_user_agent(useragent, name)
    # Older profiles / presets carry GPU strings without the PCI id and ", D3D11" that current Chrome always reports.
    try:
        webgl_vendor, webgl_renderer, gpu_note = gpu_strings.normalize(webgl_vendor, webgl_renderer, useragent)
        if gpu_note:
            print(f"[Stealth Engine] WebGL GPU: {gpu_note}", flush=True)
    except Exception as e:
        print(f"[Stealth Engine] GPU string check skipped: {e}", flush=True)

    print(f"[Stealth Engine] launch_stealth_profile called for: {name} (proxy={bool(proxy_str)}, tz={timezone_id}, seed={fingerprint_seed})", flush=True)

    px_ip, px_port = split_host_port(proxy_str.split('://', 1)[-1]) if proxy_str else ('', None)
    if proxy_str and not (px_ip and px_port and 0 < px_port < 65536):
        raise LaunchError('This profile uses a proxy, but its address or port is missing or not valid. Nothing was started, because the browser would have used your real address.')

    user_data_dir = resolve_user_data_dir(profiles_dir or PROFILES_DIR, profile_id, name)
    os.makedirs(user_data_dir, exist_ok=True)
    remember_folder_owner(user_data_dir, profile_id)
    clear_stale_locks(user_data_dir)
    if not keep_cache:
        empty_cache(user_data_dir)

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
        beyond_pc=beyond_pc,
        proxied=bool(proxy_str),
        saver=saver,
        noise=noise
    )
    if ',' in ext_dir:
        notes.append(f'The page protection could not be loaded: the folder "{user_data_dir}" contains a comma, which the browser cannot take in a list of extensions.')
    if ignores_load_extension(CHROME_EXEC):
        notes.append("This is Google's own Chrome, which no longer loads extensions from the command line, so the page protection (canvas, audio, "
                     "graphics card) is missing. Install the portable browser engine in GhostCore.")

    languages_in_prefs = prepare_preferences(user_data_dir, accept_language, locale, notes)
    custom, ext_notes = usable_extensions(custom_extensions, user_data_dir)
    notes.extend(ext_notes)

    if port is None and starts_itself_again():
        port, port_reserved = cdp_client.PORT_RANGE[0], False
        notes.append('GhostCore runs "as administrator". The browser could therefore only be started with an open DevTools port: while this window is open, any program on this '
                     'PC can read its cookies. Close GhostCore and start it normally (without "Run as administrator").')
    own_port = None
    if port is not None and not port_reserved:
        port = own_port = cdp_client.reserve_port(port or None)
    use_supervisor = _supervisor_enabled(port)

    engine = engine or CHROME_EXEC
    chrome_args = [
        engine,
        f'--user-data-dir={user_data_dir}',
        # Without a port the line's own switches come from cdp_pipe.  They make Chromium tell every page that it is driven by a program (navigator.webdriver); the person drives it.
        *([f'--remote-debugging-port={port}', f'--remote-allow-origins={get_cdp_allowed_origins(port)}'] if port is not None else ['--disable-blink-features=AutomationControlled']),
        # No window yet: the supervisor opens it when it is ready to look after it.
        *(['--silent-launch'] if use_supervisor or port is None else []),
        f'--window-size={claimed_screen(width, height)[0]},{claimed_screen(width, height)[1]}',
        f'--load-extension={",".join([ext_dir] + custom)}',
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
        f'--disk-cache-size={CACHE_BYTES}',
        # sandboxed iframes stay in the page's renderer process so the native time zone / locale reaches them too
        '--disable-features=IsolateSandboxedIframes',
        ENGINE_FEATURES_ARG,
    ]

    if useragent:
        chrome_args.append(f'--user-agent={useragent}')
    if locale and locale.strip():
        chrome_args.append(f'--lang={locale.strip()}')

    # WebRTC: the launch policy is a native setting of the browser (see profile_rules.webrtc_args): a proxied profile never lets UDP
    # skip the proxy, a direct "Chrome" profile (label "Public IP only") works through the public address and shows no local one, "Engine" leaves the engine's own default.
    webrtc_mode = profile_rules.webrtc_mode(webrtc)
    webrtc_args = profile_rules.webrtc_args(webrtc_mode, bool(proxy_str))
    chrome_args.extend(webrtc_args)
    chrome_args.extend(more_switches)
    print(f"[Stealth Engine] WebRTC: mode {webrtc_mode}, launch switches {' '.join(webrtc_args) or '(none: the engine keeps its own default)'}", flush=True)

    active_bridge, bridge_secret, local_px_port = None, '', 0
    supervisor, proc, where = None, None, port                  # `where`: how the browser is reached (its private line, or this port)
    try:
        if proxy_str:
            ptype = bridge_type_of(proxy_str)
            bridge_secret = secrets.token_urlsafe(24) if _bridge_auth_enabled() else ''
            try:
                from proxy_bridge import start_local_proxy_tunnel
                active_bridge, local_px_port = start_local_proxy_tunnel(ptype, px_ip, px_port, proxy_user, proxy_pass, auth_token=bridge_secret, private_network=private_network, tls_only=tls_only)
            except Exception as e:
                # There is no way around the bridge any more: the browser cannot log in to a proxy by itself, and it speaks no SOCKS login at all.
                raise LaunchError(f'The connection to the proxy could not be prepared ({e}). Nothing was started.') from e
            _write_proxy_auth_file(ext_dir, local_px_port, bridge_secret)
            chrome_args.extend(bridge_switches(local_px_port))
            print(f"[Stealth Engine] Proxy Bridge active: 127.0.0.1:{local_px_port} -> {ptype} {px_ip}:{px_port}"
                  f"{' (protected by a per-launch password)' if bridge_secret else ''}", flush=True)
        else:
            _write_proxy_auth_file(ext_dir, 0, '')
            chrome_args.append('--no-proxy-server')

        first_page = str(url or 'about:blank')
        if '--silent-launch' not in chrome_args:
            chrome_args.append(first_page)

        print(f"[Stealth Engine] Spawning Chrome: {engine}", flush=True)
        kwargs = {'env': browser_environment(timezone_id)}
        if sys.platform == 'win32':
            kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        else:
            kwargs.update(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if port is None:
                proc, where = cdp_pipe.start(chrome_args, keep=keep_open, **kwargs)
            else:
                proc = subprocess.Popen(chrome_args, **kwargs)
        except OSError as e:
            raise LaunchError(f'The browser could not be started ({e.strerror or e}).') from e
        details.update(where=where, pid=proc.pid)

        if use_supervisor:
            try:
                cdp_settings = build_cdp_settings(useragent, width, height, webgl_vendor, webgl_renderer, cpu_cores, memory_gb,
                                                  timezone_id, locale, accept_language, fingerprint_seed, profile_id,
                                                  os_name=os_name, beyond_pc=beyond_pc,
                                                  webrtc_off=(webrtc_mode == 'Disabled'), languages_in_prefs=languages_in_prefs,
                                                  geolocation=geolocation, noise=noise)
                cdp_settings.pop('start_url', None)
                details['settings'] = dict(cdp_settings)
                cdp_settings.update(expected_pid=proc.pid, user_data_dir=user_data_dir, open_window=True, start_url=first_page, extension_worker=_worker_of(ext_dir))
                supervisor = _supervise(where, cdp_settings, active_bridge, local_px_port, bridge_secret)
                print("[Stealth Engine] CDP supervisor started (native UA / time zone / locale / worker overrides on every tab).", flush=True)
            except Exception as e:
                raise LaunchError(f'The part of GhostCore that looks after the browser could not start ({e}).') from e
        elif port is None:
            cdp_client.open_window(where, first_page)
        if supervisor is None:
            # There is no second engine any more (the old one-shot CDP injector was removed): without the supervisor only the
            # extension protects this profile.  The extension covers the page, iframes and workers, but the browser's NATIVE
            # user-agent metadata, time zone and locale are then the real ones.  Say so clearly instead of failing quietly.
            why = ("it was switched off with GHOSTCORE_CDP_SUPERVISOR=0" if _supervisor_enabled() is False
                   else "the 'websockets' Python package is not installed (pip install -r requirements.txt)")
            print(f"[Stealth Engine] WARNING: the CDP supervisor is not running because {why}. "
                  f"Native time zone / locale / location / user-agent overrides are NOT applied to this profile.", flush=True)
            notes.append(f"The browser's own time zone, language, location and user agent are NOT covered in this window: the DevTools helper is not running because {why}.")

        pid = proc.pid
        if wait:
            try:
                answer = cdp_client.wait_for_browser(where, proc, user_data_dir)
            except cdp_client.CdpError as e:
                raise LaunchError(str(e)) from e
            pid = answer['pid']
            details['ws_path'] = answer['ws_path']
            if supervisor is not None and not supervisor.wait_until_ready(WINDOW_SECONDS):
                raise LaunchError(f'The browser started, but its window did not open: {supervisor.reason or "no answer"}.')
        details.update(user_data_dir=user_data_dir, bridge_port=local_px_port if active_bridge is not None else None,
                       proxy=f'{bridge_type_of(proxy_str)} {px_ip}:{px_port}' if proxy_str else None)
        return pid, port, active_bridge
    except Exception:
        # nothing may stay behind: no window without its protection, no open bridge port, no supervisor waiting for the next browser
        stop_supervisor(where)
        if active_bridge is not None:
            try:
                active_bridge.stop()
            except Exception:
                pass
        if proc is not None and proc.poll() is None:
            cdp_client.kill_process_tree(proc.pid)
        raise
    finally:
        if own_port is not None:
            cdp_client.release_port(own_port)


def open_tab(where, url):
    """One more tab in an open browser (`where`: its private line or its port).  It gets its address once it has its settings, like every tab a person opens."""
    supervisor = _SUPERVISORS.get(where)
    if supervisor is not None:
        supervisor.open_tab(url)
    else:                                                               # GHOSTCORE_CDP_SUPERVISOR=0
        cdp_client.open_window(where, url)


def _supervise(where, settings, bridge=None, bridge_port=0, bridge_secret=''):
    """Start the DevTools supervisor for one browser (`where`: its private line or its port)."""
    from cdp_supervisor import CdpSupervisor
    settings = dict(settings)
    if bridge is not None and bridge_secret:
        # second way to answer the bridge's login (the first is the extension): see CdpSupervisor
        settings["bridge_auth"] = {"host": "127.0.0.1", "port": int(bridge_port), "username": "ghostcore", "password": bridge_secret}
        settings["on_auth_ready"] = lambda b=bridge: b.mark_ready("devtools")
    stop_supervisor(where)
    supervisor = _SUPERVISORS[where] = CdpSupervisor(where, settings, log=lambda m: print(m, flush=True)).start()
    return supervisor


def _saved_bridge_login(user_data_dir):
    """(local port, password) the still open browser uses for its proxy bridge, as written at launch, or (None, '')."""
    try:
        with open(os.path.join(user_data_dir, 'ghostcore_ext', 'proxy_auth.js'), 'r', encoding='utf-8') as f:
            m = re.search(r'__GHOST_PROXY_AUTH = (\{.*\});', f.read())
        login = json.loads(m.group(1))
        return int(login['port']), str(login['password'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, ''


def reattach_profile(where, pid, user_data_dir, record, proxy_str='', proxy_user='', proxy_pass='', private_network=False, tls_only=False):
    """GhostCore was restarted while this browser stayed open: give it back what ended with the old GhostCore, the proxy connection (same local
    port and password) and the DevTools overrides (time zone, location, user agent ...).  `where`: the browser's private line or its port.  `record` is what the launch
    wrote down (cdp_client.read_runtime_marker).  Returns (bridge or None, notes for the person)."""
    notes, bridge, secret, bridge_port = [], None, '', record.get('bridge_port')
    if record.get('proxy') or proxy_str:
        host, px_port = split_host_port(proxy_str.split('://', 1)[-1]) if proxy_str else ('', None)
        same = bool(proxy_str) and record.get('proxy') == f'{bridge_type_of(proxy_str)} {host}:{px_port}'
        saved_port, secret = _saved_bridge_login(user_data_dir)
        if not same or not bridge_port:
            notes.append('This window lost its proxy connection when GhostCore was restarted (it cannot load pages). Stop the profile and start it again.')
        elif secret and saved_port != bridge_port:
            notes.append('The proxy connection of this window could not be restored. Stop the profile and start it again.')
        else:
            try:
                from proxy_bridge import ProxyBridge
                bridge = ProxyBridge(bridge_type_of(proxy_str), host, px_port, proxy_user, proxy_pass, secret, local_port=bridge_port, private_network=private_network, tls_only=tls_only)
                bridge.start()
                bridge.mark_ready('extension')               # it has been logged in before; nothing has to wait for it
            except OSError as e:
                bridge = None
                notes.append(f'The proxy connection of this window could not be restored ({e.strerror or e}). Stop the profile and start it again.')
    settings = record.get('settings')
    if isinstance(settings, dict) and _supervisor_enabled(where if isinstance(where, int) else None):
        _supervise(where, dict(settings, expected_pid=pid, user_data_dir=user_data_dir), bridge, bridge_port or 0, secret)
    else:
        notes.append("This window was open while GhostCore was restarted and lost its time zone, language and location overrides. Stop the profile and start it again.")
    return bridge, notes


if __name__ == '__main__':
    # Developer shortcut: python stealth_engine.py  -> launch one throw-away Windows profile
    launch_stealth_profile(
        profile_id="prof_windows_demo",
        name="Windows demo profile",
        width=1920,
        height=1080,
        useragent=sanitize_user_agent(""),
        proxy_str="",
        url="about:blank",
        webgl_vendor="Google Inc. (NVIDIA)",
        webgl_renderer="ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)",
        cpu_cores=8,
        memory_gb=16
    )
