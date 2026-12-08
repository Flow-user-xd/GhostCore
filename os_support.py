"""GhostCore runs a Windows Chromium core, so it only supports Windows profiles.

A macOS, Linux or mobile claim cannot be made consistent with the real machine: fonts, emoji, scrollbars, GPU limits,
speech voices and rendering of the host always show through.  Older versions offered those operating systems; this
module converts such a saved profile to Windows 11 (in memory when it is loaded, stored with the next save) and says so.
"""
import re

DEFAULT_GPU = ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)')
_NON_WINDOWS_TAGS = {'macos', 'mac', 'linux', 'ubuntu', 'fedora', 'android', 'ios', 'iphone', 'ipad'}
_NON_WINDOWS_GROUPS = {'mac', 'linux workstations'}
_NON_WINDOWS_GPU = re.compile(r'Metal|OpenGL|Mesa|Apple|Adreno|Mali|PowerVR|Xclipse|Basic Render', re.I)


def windows_user_agent(old_ua=''):
    m = re.search(r'Chrome/(\d+)\.', str(old_ua or ''))
    major = m.group(1) if m else '153'
    return f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36'


def to_windows(profile):
    """Change `profile` in place so that nothing in it claims a non-Windows system.
    Returns a list of short reasons (empty when the profile was already fine)."""
    reasons = []
    if not isinstance(profile, dict):
        return reasons
    os_name = str(profile.get('os') or '')
    if os_name and not os_name.startswith('Windows'):
        reasons.append(f'operating system "{os_name}"')
        profile['os'] = 'Windows 11'
    ua = str(profile.get('useragent') or '')
    if ua and 'Windows NT' not in ua:
        reasons.append('a non-Windows user agent')
        profile['useragent'] = windows_user_agent(ua)
    hw = profile.get('hardware')
    if isinstance(hw, dict):
        vendor, renderer = str(hw.get('webGlVendor') or ''), str(hw.get('webGlRenderer') or '')
        if _NON_WINDOWS_GPU.search(vendor) or _NON_WINDOWS_GPU.search(renderer) or vendor == 'Google Inc. (NVIDIA Corporation)':
            reasons.append('a non-Windows GPU string')
            hw['webGlVendor'], hw['webGlRenderer'] = DEFAULT_GPU
    if reasons:
        res = profile.get('resolution')
        if isinstance(res, dict) and res.get('dpr', 1) != 1:
            res['dpr'] = 1
        if str(profile.get('group') or '').lower() in _NON_WINDOWS_GROUPS:
            profile['group'] = 'Desktops'
        tags = profile.get('tags')
        if isinstance(tags, list):
            fixed = []
            for t in tags:
                t = 'Windows 11' if str(t).lower() in _NON_WINDOWS_TAGS else t
                if t not in fixed:
                    fixed.append(t)
            profile['tags'] = fixed
        if profile.get('browser'):
            profile['browser'] = str(profile['browser'])
    return reasons
