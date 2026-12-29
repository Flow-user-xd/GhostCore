"""Installs the browser engine GhostCore uses: a portable ungoogled-chromium for Windows from the project's own releases on GitHub.

The new engine is unpacked NEXT TO the old one and only takes its place when it is complete; the old one stays in browser_core_previous, so
one click (or --rollback) brings it back.  Nothing is ever copied over a browser that is in use.
"""
import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE_DIR = os.path.join(HERE, 'browser_core')
NEW_DIR = os.path.join(HERE, 'browser_core_new')
PREVIOUS_DIR = os.path.join(HERE, 'browser_core_previous')
ZIP_PATH = os.path.join(HERE, 'chromium_portable.zip')

ALLOWED_DOWNLOAD_PREFIX = 'https://github.com/ungoogled-software/ungoogled-chromium-windows/releases/download/'
MAX_UNPACKED_BYTES = 6 * 1024 ** 3
MAX_DOWNLOAD_BYTES = 1024 ** 3
MAX_ENTRIES = 60000
VERSION_RE = re.compile(r'^v?\d{1,3}(\.\d{1,6}){0,3}(-\d{1,3}(\.\d{1,3})?)?$')          # 158 / 158.0.8127.88 / 158.0.8127.88-1.1
TAG_RE = re.compile(r'^\d{2,3}(\.\d{1,6}){3}-\d{1,3}(\.\d{1,3})?$')


def asset_url(tag):
    """The one address a release is downloaded from.  Built here from a checked tag, never taken from a request."""
    if not TAG_RE.match(str(tag or '')):
        raise ValueError(f'not a release tag: {str(tag)[:60]!r}')
    return f'{ALLOWED_DOWNLOAD_PREFIX}{tag}/ungoogled-chromium_{tag}_windows_x64.zip'


def _release(tag, sha256='', label=''):
    version = tag.split('-')[0]
    return {'label': label or f'Chromium {version} ({tag})', 'version': version, 'tag': tag, 'major': version.split('.')[0], 'url': asset_url(tag), 'sha256': sha256}


# Only used when GitHub's list cannot be read and no earlier list is stored.  With the checksums GitHub publishes for these files.
CURATED_VERSIONS = [
    _release('158.0.8127.107-1.1', '962185d5444fd0fa852b0d4ccbf1773a55c1797394621c087c85464cfc7b3cb4'),
    _release('157.0.8103.78-1.1', '2b1d113b055f827b573cd1fa2bc46511691c0aa427802397cfc05e52350ef212'),
    _release('156.0.8078.79-1.1', 'a97c5378e16075967660f85cc34150444a9cfbc79733f048b9c6b42a851e4eb9'),
]
TESTED_MAJOR = 158               # the newest engine series this version of GhostCore was tested with (the dashboard says so before it offers a newer one)
_source = {'name': 'built-in'}


def release_source():
    """Where the last list came from: 'github' (now), 'cache' (an earlier list) or 'built-in' (GitHub could not be reached)."""
    return _source['name']


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _check_zip_is_sane(zip_ref):
    """Refuse archives with path tricks or absurd sizes before extracting anything."""
    infos = zip_ref.infolist()
    if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_UNPACKED_BYTES:
        raise RuntimeError('Archive is unreasonably large; refusing to extract.')
    for i in infos:
        name = i.filename.replace('\\', '/')
        if name.startswith('/') or re.match(r'^[A-Za-z]:', name) or '..' in name.split('/'):
            raise RuntimeError(f'Archive contains an unsafe path ({i.filename!r}); refusing to extract.')


def get_cache_path():
    return os.path.join(ENGINE_DIR, 'releases_cache.json')


def _read_cache():
    try:
        with open(get_cache_path(), 'r', encoding='utf-8') as f:
            cached = json.load(f)
        good = [r for r in cached.get('releases') or [] if isinstance(r, dict) and TAG_RE.match(str(r.get('tag') or ''))]
        return float(cached.get('timestamp') or 0), [_release(r['tag'], str(r.get('sha256') or '').lower()) for r in good]
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0, []


def fetch_all_releases(force_refresh=False):
    """
    Fetch up to 100 releases from GitHub API with local caching (12 hours).
    Returns a list of dicts: {'label', 'version', 'tag', 'major', 'url', 'sha256'}, newest first.
    """
    stored_at, cached = _read_cache()
    if cached and not force_refresh and time.time() - stored_at < 43200:
        _source['name'] = 'cache'
        return cached
    try:
        req = urllib.request.Request(
            'https://api.github.com/repos/ungoogled-software/ungoogled-chromium-windows/releases?per_page=100',
            headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/vnd.github+json'}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read(32 * 1024 * 1024).decode('utf-8'))
        results = []
        for rel in data:
            tag = str(rel.get('tag_name') or '')
            if not TAG_RE.match(tag):
                continue
            wanted = asset_url(tag).rsplit('/', 1)[1]
            asset = next((a for a in rel.get('assets') or [] if a.get('name') == wanted), None)
            if asset:
                # GitHub reports a SHA-256 for release assets; used to verify the download.
                digest = str(asset.get('digest') or '').lower()
                results.append(_release(tag, digest.split(':', 1)[1] if digest.startswith('sha256:') else ''))
        if results:
            _source['name'] = 'github'
            try:
                os.makedirs(ENGINE_DIR, exist_ok=True)
                with open(get_cache_path(), 'w', encoding='utf-8') as f:
                    json.dump({'timestamp': time.time(), 'releases': results}, f, indent=2)
            except OSError:
                pass
            return results
    except Exception:
        pass
    if cached:
        _source['name'] = 'cache'
        return cached
    _source['name'] = 'built-in'
    return list(CURATED_VERSIONS)


def version_key(version):
    """'158.0.8127.88' -> (158, 0, 8127, 88), so that versions can be compared; () when it is none."""
    parts = str(version or '').split('.')
    return tuple(map(int, parts)) if all(p.isdigit() for p in parts) else ()


def newest_release(releases):
    """The release with the highest version.  (GitHub's list goes by date: a repair of an old series can stand in front.)"""
    return max(releases, key=lambda r: (version_key(r['version']), r['tag']), default=None)


def fetch_latest_releases(limit=3):
    """Return top distinct major curated or newest releases."""
    all_rels = fetch_all_releases()
    if not all_rels:
        return CURATED_VERSIONS[:limit]
    distinct = []
    seen_majors = set()
    for r in all_rels:
        m = r.get('major')
        if m and m not in seen_majors:
            seen_majors.add(m)
            distinct.append(r)
        if len(distinct) >= limit:
            break
    if len(distinct) < limit:
        distinct = all_rels[:limit]
    return distinct

def get_all_available_series():
    """Return sorted list of all available major series versions, e.g. ['154', '153', '152', ...]"""
    all_rels = fetch_all_releases()
    majors = set()
    for r in all_rels:
        m = r.get('major', '')
        if m.isdigit():
            majors.add(m)
    return sorted(list(majors), key=lambda x: int(x), reverse=True)

def fetch_series_releases(series_str):
    """Return all releases matching a specific major series (e.g. '150', '148', '149')."""
    clean_series = str(series_str).strip().lstrip('v')
    all_rels = fetch_all_releases()
    matches = []
    for r in all_rels:
        m = r.get('major', '')
        tag = r.get('tag', '')
        ver = r.get('version', '')
        if m == clean_series or ver.startswith(clean_series + '.') or tag.startswith(clean_series + '.'):
            matches.append(r)
    return matches

def probe_direct_url(tag):
    """Verify if a direct GitHub release asset URL exists via HTTP HEAD."""
    try:
        url = asset_url(tag)
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}, method='HEAD')
        with urllib.request.urlopen(req, timeout=6) as resp:
            if resp.status in (200, 302):
                return url
    except Exception:
        pass
    return None


def _probe(query):
    """A release that is not in the list (GitHub's list ends after 100): ask for the file itself."""
    tags = [query] if '-' in query else [f"{query}-1.1", f"{query}-1", f"{query}-1.2", f"{query}-2.1"]
    return next((_release(tag) for tag in tags if TAG_RE.match(tag) and probe_direct_url(tag)), None)


def _clean_query(ver_input):
    query = str(ver_input or '').strip().lower().lstrip('v')
    return query if VERSION_RE.match(query) else ''


def fetch_specific_version(ver_input):
    """
    The release for a version or tag ('158.0.8127.88', '150.0.7871.186-1.1') or the newest one of a series ('158'), or None when there is none.
    """
    query = _clean_query(ver_input)
    if not query:
        return None
    all_rels = fetch_all_releases()
    for r in all_rels:
        if query in (r.get('version'), r.get('tag')):
            return r
    for r in all_rels:                               # the list is newest first
        if r.get('version', '').startswith(query + '.') or r.get('tag', '').startswith(query + '-') or r.get('tag', '').startswith(query + '.'):
            return r
    return _probe(query)


def search_all_specific_versions(ver_input):
    """
    Returns a list of all matching versions for a specific string.
    Useful for frontend queries that expect multiple results.
    """
    query = _clean_query(ver_input)
    if not query:
        return []
    matches = [r for r in fetch_all_releases() if r.get('version', '').startswith(query) or query in r.get('tag', '')]
    if matches:
        return matches
    found = _probe(query)
    return [found] if found else []


def prompt_version_choice(top_versions):
    while True:
        print("\n" + "=" * 65)
        print("   [+]  GhostCore Studio -- Chromium Browser Core Setup")
        print("=" * 65)
        print("Select a portable Ungoogled Chromium version to install:\n")
        
        for i, v in enumerate(top_versions[:3], 1):
            print(f"  [{i}] {v['label']}")
        
        print("  [4] Filter by Major Series (e.g. 150, 149, 148...) -> List & Pick")
        print("  [5] Custom Specific Version (e.g. 158.0.8127.107, 150.0.7871.186)")
        print("\n" + "-" * 65)
        
        choice = input("Enter choice [1-5] (Press Enter for [1]): ").strip()
        
        if choice in ('', '1'):
            return top_versions[0]
        elif choice == '2' and len(top_versions) > 1:
            return top_versions[1]
        elif choice == '3' and len(top_versions) > 2:
            return top_versions[2]
            
        elif choice == '4':
            available_majors = get_all_available_series()
            while True:
                print("\n" + "=" * 65)
                print("   [Option 4] Filter Chromium Releases by Major Series")
                print("=" * 65)
                print(f"Available major series detected: {', '.join(available_majors[:12])}...")
                print("-" * 65)
                series_input = input("\nEnter major series (e.g. 150, 149, 148, 146) [or '0' to back]: ").strip().lower()
                
                if series_input in ('0', 'b', 'back', 'exit', 'q'):
                    break
                if not series_input:
                    continue
                    
                series_clean = series_input.lstrip('v')
                print(f"\n[*] Fetching releases for Chromium series '{series_clean}'...")
                series_releases = fetch_series_releases(series_clean)
                
                if not series_releases:
                    print(f"\n[!] No releases found for series '{series_clean}'.")
                    print(f"    Available series: {', '.join(available_majors[:12])}")
                    continue
                    
                while True:
                    print(f"\nFound {len(series_releases)} release(s) for Chromium {series_clean} series:")
                    print("-" * 65)
                    for idx, r in enumerate(series_releases, 1):
                        latest_badge = " [Latest in series]" if idx == 1 else ""
                        print(f"  [{idx}] {r['label']}{latest_badge}")
                    print("  [0] Back to series selection")
                    print("-" * 65)
                    
                    sub_choice = input(f"Select version [1-{len(series_releases)}] (Press Enter for [1], '0' for back): ").strip()
                    if sub_choice == '0':
                        break
                    if sub_choice in ('', '1'):
                        return series_releases[0]
                    try:
                        sub_idx = int(sub_choice) - 1
                        if 0 <= sub_idx < len(series_releases):
                            return series_releases[sub_idx]
                        else:
                            print(f"[!] Please enter a number between 1 and {len(series_releases)}.")
                    except ValueError:
                        print(f"[!] Invalid input. Please enter a number between 1 and {len(series_releases)}.")
                        
        elif choice == '5':
            while True:
                print("\n" + "=" * 65)
                print("   [Option 5] Install Specific Chromium Version")
                print("=" * 65)
                ver_input = input("Enter specific version or tag (e.g. 158.0.8127.107, 150.0.7871.186) [or '0' to back]: ").strip()
                
                if ver_input in ('0', 'b', 'back', 'exit', 'q'):
                    break
                if not ver_input:
                    continue
                    
                print(f"\n[*] Searching releases and verifying asset for version '{ver_input}'...")
                specific = fetch_specific_version(ver_input)
                if specific:
                    print("\n[+] Successfully verified release package:")
                    print(f"    Label:   {specific['label']}")
                    print(f"    Version: {specific['version']}")
                    print(f"    URL:     {specific['url']}\n")
                    confirm = input("Proceed with installation of this version? [Y/n]: ").strip().lower()
                    if confirm in ('', 'y', 'yes'):
                        return specific
                else:
                    print(f"\n[!] Could not locate a verified Windows x64 release for '{ver_input}'.")
                    print("    Examples of valid versions: 158.0.8127.107, 150.0.7871.186, 148.0.7778.215")
                    print("    Please verify the version and try again.\n")
        else:
            print("[!] Invalid selection. Please enter a number between 1 and 5.")

# ---------------------------------------------------------------------------------------------- download
def _download(url, zip_path, say):
    """Fetch the package, going on where an interrupted attempt stopped.  Raises RuntimeError with a sentence for the person."""
    total, problem = 0, ''
    for attempt in range(10):
        have = os.path.getsize(zip_path) if os.path.exists(zip_path) else 0
        if total and have == total:
            return
        if have > MAX_DOWNLOAD_BYTES or (total and have > total):
            os.remove(zip_path)
            have = 0
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        if have:
            headers['Range'] = f'bytes={have}-'
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as resp:
                if have and resp.status != 206:
                    have = 0                         # the server sends the whole file again: start over instead of appending it
                length = int(resp.headers.get('Content-Length') or 0)
                total = have + length if length else 0
                last = 0.0
                with open(zip_path, 'ab' if have else 'wb') as out:
                    while True:
                        block = resp.read(1024 * 256)
                        if not block:
                            break
                        out.write(block)
                        have += len(block)
                        if have > MAX_DOWNLOAD_BYTES:
                            raise RuntimeError('The download is far larger than a browser package; it was stopped.')
                        if time.time() - last > 0.5:
                            last = time.time()
                            say(have, total)
            say(have, total)
            if not total or have == total:
                return
            problem = 'the connection ended early'
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:               # "nothing after that": the stored part does not fit this file
                os.remove(zip_path)
                continue
            if e.code in (401, 403, 404, 410, 451):
                raise RuntimeError(f'GitHub does not have this package (answer {e.code}). Choose another version.') from e
            problem = f'answer {e.code}'
        except (OSError, http.client.HTTPException) as e:
            problem = str(getattr(e, 'reason', None) or e)
        print(f"\n[Portable Engine] Download interrupted ({problem}). Attempt {attempt + 2} of 10 in 2 s...", flush=True)
        time.sleep(2)
    raise RuntimeError(f'The download did not finish ({problem}). Check the internet connection and try again.')


# ---------------------------------------------------------------------------------------------- install
def _unpack(zip_path):
    """Unpack the package beside the installed engine; returns the folder that holds chrome.exe."""
    shutil.rmtree(NEW_DIR, ignore_errors=True)
    with zipfile.ZipFile(zip_path, 'r') as zf:
        _check_zip_is_sane(zf)
        inside = [i.filename.replace('\\', '/') for i in zf.infolist()]
        homes = sorted((n.rsplit('/', 1)[0] if '/' in n else '' for n in inside if n.rsplit('/', 1)[-1].lower() == 'chrome.exe'), key=len)
        if not homes:
            raise RuntimeError('This package contains no chrome.exe, so it was not installed.')
        zf.extractall(NEW_DIR)
    folder = os.path.join(NEW_DIR, *homes[0].split('/')) if homes[0] else NEW_DIR
    if os.path.getsize(os.path.join(folder, 'chrome.exe')) < 100 * 1024:
        raise RuntimeError('The chrome.exe in this package is not complete, so it was not installed.')
    return folder


IN_USE = 'The browser engine is still in use, so it was not replaced. Close every GhostCore browser window (and GhostCore itself, when this was started from a .bat file), then try again.'


def _has_engine(folder):
    return os.path.isfile(os.path.join(folder, 'chrome.exe'))


def _move(src, dst):
    for attempt in range(10):
        try:
            os.rename(src, dst)
            return
        except OSError:
            if attempt == 9:
                raise
            time.sleep(0.5)                          # virus scanners look at new files for a moment


def _put_in_place(new_folder):
    """The new engine takes the place of the old one, which stays in browser_core_previous.  All or nothing: when Windows refuses because a
    file is in use, everything is as it was before."""
    older = PREVIOUS_DIR + '_old'
    shutil.rmtree(older, ignore_errors=True)
    if os.path.isfile(get_cache_path()):
        shutil.copy2(get_cache_path(), os.path.join(new_folder, 'releases_cache.json'))
    keep = _has_engine(ENGINE_DIR)
    if os.path.isdir(PREVIOUS_DIR):
        _move(PREVIOUS_DIR, older)
    try:
        if os.path.isdir(ENGINE_DIR):
            _move(ENGINE_DIR, PREVIOUS_DIR)
    except OSError as e:
        if os.path.isdir(older):
            _move(older, PREVIOUS_DIR)
        raise RuntimeError(IN_USE) from e
    try:
        _move(new_folder, ENGINE_DIR)
    except OSError as e:
        if os.path.isdir(PREVIOUS_DIR):
            _move(PREVIOUS_DIR, ENGINE_DIR)
        if os.path.isdir(older):
            _move(older, PREVIOUS_DIR)
        raise RuntimeError(f'The new engine could not be put in place ({e.strerror or e}); the old one is still there.') from e
    if not keep:                                     # there was no engine before, only the stored release list
        shutil.rmtree(PREVIOUS_DIR, ignore_errors=True)
    shutil.rmtree(older, ignore_errors=True)
    shutil.rmtree(NEW_DIR, ignore_errors=True)


def has_previous_engine():
    return _has_engine(PREVIOUS_DIR)


def rollback_engine():
    """Swap the engine with the one before it (and back again).  Raises RuntimeError when there is none or a browser is open."""
    if not _has_engine(PREVIOUS_DIR):
        raise RuntimeError('There is no earlier engine to go back to.')
    aside = ENGINE_DIR + '_swap'
    shutil.rmtree(aside, ignore_errors=True)
    there = os.path.isdir(ENGINE_DIR)                # (not there: an installation was cut off between its two renames)
    try:
        if there:
            _move(ENGINE_DIR, aside)
    except OSError as e:
        raise RuntimeError(IN_USE) from e
    try:
        _move(PREVIOUS_DIR, ENGINE_DIR)
    except OSError as e:
        if there:
            _move(aside, ENGINE_DIR)
        raise RuntimeError(f'The earlier engine could not be put in place ({e.strerror or e}); nothing was changed.') from e
    if there:
        _move(aside, PREVIOUS_DIR)
    return os.path.join(ENGINE_DIR, 'chrome.exe')


def choose_release(chosen_version):
    """The release for what a person typed: a version, a tag, a series, 'newest', or 1-3 for the entries of the short list.  Raises RuntimeError when there is
    none: it used to install the newest version instead, without a word."""
    text = str(chosen_version).strip()
    if text.lower() == 'newest':
        return newest_release(fetch_all_releases(force_refresh=True))
    if text in ('1', '2', '3'):
        versions = fetch_latest_releases(3)
        if int(text) <= len(versions):
            return versions[int(text) - 1]
    found = fetch_specific_version(text)
    if not found:
        raise RuntimeError(f'There is no Windows package for version "{text[:40]}".')
    return found


def download_and_setup_portable_chromium(force_interactive=False, chosen_version=None, progress_callback=None, may_replace=None):
    """Download, check and install an engine; returns the path of chrome.exe, or None (the reason was printed and given to progress_callback).
    `may_replace`: asked right before the swap; False when a browser was started in the meantime."""
    tell = progress_callback or (lambda info: None)
    chrome_exec = os.path.join(ENGINE_DIR, 'chrome.exe')
    if os.path.exists(chrome_exec) and not force_interactive and not chosen_version:
        print(f"[Portable Engine] Portable Chromium already installed at: {chrome_exec}")
        tell({"status": "ready", "percent": 100, "chromePath": chrome_exec})
        return chrome_exec
    try:
        if chosen_version:
            selected = choose_release(chosen_version)
        elif force_interactive:
            selected = prompt_version_choice(fetch_latest_releases(3))
        else:
            selected = fetch_latest_releases(3)[0]
        url = asset_url(selected['tag'])
        print(f"\n[Portable Engine] Selected: {selected['label']}")
        print(f"[Portable Engine] Downloading from: {url}")
        tell({"status": "downloading", "percent": 0, "label": selected['label'], "version": selected['version']})
        if shutil.disk_usage(HERE).free < 1.5 * 1024 ** 3:
            raise RuntimeError('There is not enough free space on this drive (1.5 GB are needed while the engine is unpacked).')

        def progress(have, total):
            percent = int(have * 100 / total) if total else 0
            sys.stdout.write(f"\r[Portable Engine] Downloading: {percent}% [{have / 1048576:.1f} MB / {total / 1048576:.1f} MB]")
            sys.stdout.flush()
            tell({"status": "downloading", "percent": percent, "mb_done": round(have / 1048576, 1), "mb_total": round(total / 1048576, 1), "label": selected['label']})

        if os.path.exists(ZIP_PATH):
            os.remove(ZIP_PATH)
        _download(url, ZIP_PATH, progress)

        # Integrity check: GitHub's published SHA-256 for the asset, or one you pin yourself.
        expected_sha = (os.environ.get('GHOSTCORE_CHROMIUM_SHA256') or selected.get('sha256') or '').strip().lower()
        actual_sha = _sha256_file(ZIP_PATH)
        if expected_sha and actual_sha != expected_sha:
            os.remove(ZIP_PATH)
            raise RuntimeError(f'The checksum does not match, so the download was deleted (expected {expected_sha}, got {actual_sha}).')
        if expected_sha:
            print(f"\n[Portable Engine] SHA-256 verified: {actual_sha}")
        else:
            print(f"\n[Portable Engine] No published checksum for this release. SHA-256 of the download: {actual_sha}")
            print("[Portable Engine] You can compare it with the release page, or pin it with GHOSTCORE_CHROMIUM_SHA256.")

        print("[Portable Engine] Unpacking...")
        tell({"status": "extracting", "percent": 100, "label": selected['label']})
        folder = _unpack(ZIP_PATH)
        if may_replace is not None and not may_replace():
            raise RuntimeError(IN_USE)
        _put_in_place(folder)
        os.remove(ZIP_PATH)
        print(f"[Portable Engine] Portable Chromium successfully installed to:\n  {chrome_exec}")
        tell({"status": "ready", "percent": 100, "chromePath": chrome_exec, "version": selected['version'], "checksum": bool(expected_sha)})
        return chrome_exec
    except (Exception, KeyboardInterrupt) as e:
        text = 'stopped' if isinstance(e, KeyboardInterrupt) else str(e)
        print(f"\n[Portable Engine Error] Failed to setup portable Chromium: {text}")
        shutil.rmtree(NEW_DIR, ignore_errors=True)
        tell({"status": "error", "error": text})
        return None


def main(argv):
    ap = argparse.ArgumentParser(description="Downloads, checks and installs GhostCore's browser engine (browser_core). Without an option: the newest one, if there is none yet.")
    what = ap.add_mutually_exclusive_group()
    what.add_argument('--interactive', '--choose', action='store_true', help='show a list and ask')
    what.add_argument('--version', '--series', '--choice', '-c', '-v', '-s', metavar='X', help="a version (158.0.8127.88), the newest one of a series (158), or 'newest'")
    what.add_argument('--rollback', action='store_true', help='go back to the engine that was installed before')
    what.add_argument('--status', action='store_true', help='which one is installed, and is there a newer one')
    args = ap.parse_args(argv)
    if args.rollback:
        try:
            print(f"[Portable Engine] The earlier engine is back: {rollback_engine()}")
            return 0
        except RuntimeError as e:
            print(f"[Portable Engine Error] {e}")
            return 1
    if args.status:
        import stealth_engine
        here, newest = os.path.join(ENGINE_DIR, 'chrome.exe'), newest_release(fetch_all_releases(force_refresh=True))
        print(f"Installed: {stealth_engine._detect_installed_chromium_version(here)[1] if os.path.exists(here) else 'none'}. Newest: {newest['version'] if newest else 'unknown'}. GhostCore was tested with series {TESTED_MAJOR}.")
        if newest and version_key(newest['version'])[0] > TESTED_MAJOR:
            print(f"Series {newest['major']} is newer than that: look at a profile with it first (Check this profile).")
        return 0
    return 0 if download_and_setup_portable_chromium(force_interactive=args.interactive, chosen_version=args.version) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
