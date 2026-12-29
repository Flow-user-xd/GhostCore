"""The text behind "Copy a report": what somebody needs who is asked for help with GhostCore, without anything secret in it.

Nothing is sent anywhere.  The person sees the text, and copies it or not.  Names, addresses, logins and codes are replaced as a whole by what they were ("[address]"): the
first letters of a password are a hint, too.  Mask gets the secrets that are known (stored profiles and proxies, the access token); patterns take care of the rest.
"""
import getpass
import ipaddress
import os
import platform
import re
import socket
import time

LOG_BYTES = 512 * 1024                   # how far back the log is read
LOG_ENTRIES, LOG_HOURS = 25, 48
ENTRY_LIMIT = 700                        # of one entry in the log (a long traceback keeps its end)

# A whole address, with the login in it; addresses of this PC and the made-up names of the check stay.
_WEB_ADDRESS = re.compile(r'\b[a-z][a-z0-9+.-]*://(?!127\.0\.0\.1[:/]|localhost[:/]|[a-z0-9.-]*\.test[:/]|\[::1\])[^\s\'"<>]+', re.I)
_MAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
_IPV4 = re.compile(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)')
_IPV6 = re.compile(r'(?<![\w:.])[0-9a-f]*:[0-9a-f:]*:[0-9a-f:.]*(?:%\w+)?(?![\w:])', re.I)
_HOME = re.compile(r'([A-Z]:[\\/]+Users[\\/]+|/home/|/Users/)(?:[^\\/\'"\n]+(?=[\\/])|[^\\/\s\'"]+)', re.I)
_BASIC = re.compile(r'\b(Basic|Bearer) +[\w+/=.~-]{4,}', re.I)
_CODE = re.compile(r'(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{28,}(?![\w-])')
_SITE = re.compile(r'(?<![\w.@/\\-])(?!navigator\.|window\.|document\.)(?:[a-z0-9-]+\.)+([a-z]{2,24})(?![\w-]|\.\w)', re.I)
# What looks like the name of a website and is none: files, and names in program code
_FILES = {'py', 'pyc', 'js', 'json', 'exe', 'dll', 'log', 'txt', 'html', 'css', 'bat', 'cmd', 'md', 'zip', 'xz', 'tgz', 'tar', 'gz', 'tmp', 'bak', 'pak', 'dat', 'bin', 'ico', 'yml', 'ini', 'lock', 'db',
          'token', 'damaged', 'cfg', 'png', 'svg', 'csv', 'part', 'migrating', 'test'}


class Mask:
    """mask(text) -> the text without secrets.  `known`: {secret: what stands in its place}."""

    def __init__(self, known=()):
        known = {str(k).strip(): v for k, v in dict(known).items()}
        for user in _user_names():
            known.setdefault(user, '[user]')
        name = socket.gethostname()
        if name and name.lower() not in ('localhost',):
            known.setdefault(name, '[this PC]')
        # The longest first: a user name can be a part of a password.  One or two letters are no secret and stand in every other word.
        self._known = sorted(((k, v) for k, v in known.items() if len(k) >= 3), key=lambda kv: -len(kv[0]))

    def __call__(self, text, log=False):
        """`log`: a line of the log, where names of websites can stand (in the results of a check they cannot)."""
        # Passwords with signs in them first: a pattern could otherwise take a part of one and leave the rest.  Plain words after the patterns: "bob" is also in bob@example.com.
        text = self._replace(str(text), lambda secret: not re.fullmatch(r'[\w.-]+', secret))
        text = _MAIL.sub('[e-mail]', _WEB_ADDRESS.sub('[web address]', text))
        text = self._replace(text, lambda secret: True)
        text = _HOME.sub(lambda m: m.group(1) + '[user]', text)
        text = _IPV6.sub(_address, text)
        text = _IPV4.sub(_address, text)
        text = _CODE.sub('[code]', _BASIC.sub(r'\1 [login]', text))
        return _SITE.sub(_site, text) if log else text

    def _replace(self, text, which):
        for secret, instead in self._known:
            if which(secret) and secret.lower() in text.lower():
                whole = instead != '[password]' or len(secret) < 6             # a name only where it stands alone, a password also inside of something
                text = re.sub(r'(?<!\w)' * (whole and secret[0].isalnum()) + re.escape(secret) + r'(?!\w)' * (whole and secret[-1].isalnum()), lambda m: instead, text, flags=re.I)
        return text


def _user_names():
    """The person's name in Windows, and the name of their folder, which can be another one."""
    names = [os.path.basename(os.path.expanduser('~'))]
    try:
        names.append(getpass.getuser())
    except Exception:                                  # (no name in the environment)
        pass
    return [n for n in names if n and n.lower() not in ('root', 'users')]


def _address(m):
    text = m.group(0)
    try:
        ip = ipaddress.ip_address(text.split('%')[0])
    except ValueError:
        return text                                    # a time, a version ...
    return text if ip.is_loopback or ip.is_unspecified else '[address]'


def _site(m):
    text, last = m.group(0), m.group(1)
    return text if last.lower() in _FILES or last != last.lower() else '[website]'


def known_secrets(profiles, proxies, token=''):
    """What must not be in a report, from the stored profiles and proxies: {secret: replacement}.  Every profile keeps a number, so that two lines about it still belong together."""
    known = {}

    def proxy(px):
        for key, instead in (('password', '[password]'), ('username', '[login]'), ('rotateUrl', '[link]'), ('label', '[name]'), ('ip', '[address]'), ('exitIp', '[address]')):
            if px.get(key):
                known.setdefault(str(px[key]), instead)
    for n, p in enumerate((p for p in profiles or [] if isinstance(p, dict)), 1):
        for key in ('name', 'id'):
            if p.get(key):
                known.setdefault(str(p[key]), f'[profile {n}]')
        for key in ('notes', 'startUrl', 'group', 'fingerprintSeed', 'canvasSeed'):
            if isinstance(p.get(key), str) and p[key].strip():
                for line in [p[key], *(p[key].split('\n') if key == 'notes' else [])]:
                    known.setdefault(line, f'[{key}]')
        for one in list(p.get('customExtensions') or []) + list(p.get('tags') or []):
            if isinstance(one, str) and len(one) > 3 and not re.fullmatch(r'(?i)chrome|stealth|windows \d+|.*\b(nvidia|amd|intel|radeon|geforce|rtx|gtx|iris|uhd|arc)\b.*', one):
                known.setdefault(one, '[own text]')
        proxy(p.get('proxy') or {})
    for px in proxies or []:
        if isinstance(px, dict):
            proxy(px)
            if px.get('name') or px.get('label'):
                known.setdefault(str(px.get('name') or px.get('label')), '[proxy]')
    if token:
        known[token] = '[code]'
    return known


# ---------------------------------------------------------------------------------------------- the log
def last_warnings(path, now=None, hours=LOG_HOURS, count=LOG_ENTRIES):
    """The last warnings and errors in ghostcore.log (with what belongs to them), oldest first."""
    try:
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - LOG_BYTES))
            lines = f.read().decode('utf-8', 'replace').splitlines()
    except OSError:
        return []
    since, entries = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime((now or time.time()) - hours * 3600)), []
    for line in lines:
        m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ \[(\w+)\] ', line)
        if m:
            entries.append([m.group(1), m.group(2), line])
        elif entries:
            entries[-1][2] += '\n' + line
    out = [text for at, level, text in entries if level in ('WARNING', 'ERROR', 'CRITICAL') and at >= since]
    return [t if len(t) <= ENTRY_LIMIT else t[:ENTRY_LIMIT // 3] + ' ... ' + t[-(ENTRY_LIMIT * 2 // 3):] for t in out[-count:]]


# ---------------------------------------------------------------------------------------------- the text
def system_line():
    return f'Python {platform.python_version()}, {platform.system()} {platform.release()} ({platform.version()}), {platform.machine()}'


def _check_lines(check, mask):
    head, out = f"Check of {mask(check.get('name') or 'a profile')} ({time.strftime('%d %b %Y, %H:%M', time.localtime(check['at']))}, {check.get('seconds', '?')} s): ", []
    result = check.get('result')
    if not result:
        return [head + 'NOT FINISHED. ' + mask(check.get('error') or '')]
    out.append(head + (f"all {result['passed']} checks passed" if result['ok'] else f"{result['failed']} of {result['passed'] + result['failed']} checks FAILED"))
    out += ['  It is set up as: ' + mask(check['claims'])] if check.get('claims') else []
    for group in result['groups']:
        out.append(f"  {'WRONG' if group['failed'] else 'fine '} {group['title']}: {group['passed']} passed" + (f", {group['failed']} failed" if group['failed'] else ''))
        for one in group['bad']:
            out.append(f"        FAILED  {one['text']}" + (f"  ->  {mask(one['detail'])}" if one['detail'] else ''))
    notes = [(g['title'], n) for g in result['groups'] for n in g['notes']]
    if notes:
        out.append('  Measured, or known to be different:')
        out += [f"        {title}: {n['text']}  ->  {mask(n['detail'])}" for title, n in notes]
    for heading, lines in (('Chosen in the profile', result.get('choices')), ('Not part of the check', result.get('left_out'))):
        if lines:
            out.append(f'  {heading}:')
            out += ['        ' + mask(line) for line in lines]
    return out


def text(facts, mask, check=None, warnings=(), now=None):
    """The whole report.  `facts`: [(what, value)]; `check`: the last check of a profile (check_run.py) or None; `warnings`: entries of the log."""
    out = ['GhostCore report, ' + time.strftime('%d %b %Y, %H:%M', time.localtime(now or time.time())), '']
    out += [f'{name}: {mask(value)}' for name, value in facts]
    if check:
        out += [''] + _check_lines(check, mask)
    out += ['', f'Warnings in ghostcore.log ({LOG_HOURS} hours, the last {LOG_ENTRIES} at most):']
    out += ['  ' + mask(entry, log=True).replace('\n', '\n      ') for entry in warnings] or ['  none']
    out += ['', 'Names, addresses, logins and codes were replaced by words in [ ].']
    return '\n'.join(out) + '\n'
