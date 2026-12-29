"""What comes in through the API is looked at here before it is used or stored."""
import re
import unicodedata
import urllib.request
import uuid

import data_saver
import launcher_bat
import places
import profile_rules
import secure_store
import stealth_engine
from errors import ApiError

app = None                     # server.py, what all parts share: it puts itself here when it is loaded


_PROFILE_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,64}$')


def is_valid_profile_id(profile_id):
    """Profile ids end up in folder names, so only plain characters are allowed."""
    return (isinstance(profile_id, str) and bool(_PROFILE_ID_RE.match(profile_id))
            and profile_id not in ('.', '..') and '..' not in profile_id)


def _records(data, key):
    """The list a save request must contain.  Nothing is assumed: a request that arrived empty or cut off once wrote an empty list over everything."""
    value = data.get(key)
    if not isinstance(value, list) or any(not isinstance(r, dict) for r in value):
        raise ApiError(400, f'The request has no proper "{key}" list, so nothing was saved.')
    return value


GROUP_LIMIT, LABEL_LIMIT, NOTES_LIMIT = 60, 60, 4000


def _plain_text(value, limit, lines=False):
    """What a person typed, without control characters; '' for anything that is no text.  `lines`: it may have several, and keeps its spaces."""
    if not isinstance(value, str):
        return ''
    text = ''.join(c if c == '\n' or unicodedata.category(c) not in ('Cc', 'Cs', 'Zl', 'Zp') else ' ' for c in value.replace('\r\n', '\n').replace('\r', '\n'))
    text = '\n'.join(row.rstrip() for row in text.split('\n')) if lines else ' '.join(text.split())
    return text.strip()[:limit].rstrip()


def _checked_profiles(profiles):
    seen = set()
    for p in profiles:
        if not is_valid_profile_id(p.get('id')):
            raise ApiError(400, "Invalid profile id (use letters, digits, '.', '_' or '-').")
        if p['id'] in seen:
            raise ApiError(400, f"Two profiles have the same id ({p['id']}), so nothing was saved.")
        seen.add(p['id'])
        for key in ('resolution', 'hardware', 'proxy', 'storage'):
            if p.get(key) is not None and not isinstance(p[key], dict):
                raise ApiError(400, f'The profile "{str(p.get("name") or p["id"])[:60]}" is damaged ({key}), so nothing was saved.')
        if not re.fullmatch(r"[A-Za-z0-9 ./;:,()_+-]{0,400}", str(p.get('useragent') or '')):      # nothing else belongs in one (quotes, & ... do in an attack)
            p['useragent'] = stealth_engine.sanitize_user_agent('')
        if not isinstance(p.get('name'), str) or not p['name'].strip():
            p['name'] = p['id']
        p['name'] = p['name'][:120]
        if p.get('throwAway') is not True:                   # (only a clear yes: this mark erases things)
            p.pop('throwAway', None)
        p.pop('locked', None)                                # (whether it has a password is seen from its files, see with_status)
        for key, limit in (('group', GROUP_LIMIT), ('notes', NOTES_LIMIT)):
            _keep_text(p, key, _plain_text(p.get(key), limit, lines=key == 'notes'))
        p['saver'] = data_saver.clean(p.get('saver'))
        if not p['saver']:
            del p['saver']
        if isinstance(p.get('proxy'), dict):
            _only_real_https(p['proxy'])
            for key in ('label', 'group', 'rotateUrl'):      # (these belong to the entry on the Proxies page)
                p['proxy'].pop(key, None)
    return profiles


def _keep_text(record, key, text):
    if text:
        record[key] = text
    else:
        record.pop(key, None)


def _only_real_https(proxy):
    """`tlsOnly`: encrypted or not at all.  Only an HTTPS proxy can keep that promise."""
    if proxy.get('tlsOnly') is not True or str(proxy.get('type') or '').upper() != 'HTTPS':
        proxy.pop('tlsOnly', None)


def _checked_link(value):
    """The seller's link that gives a proxy a new address, or ''.  Raises ApiError."""
    link = str(value or '').strip()
    if not link:
        return ''
    try:
        parts = urllib.parse.urlsplit(link)
        good = parts.scheme in ('http', 'https') and parts.hostname and (parts.port is None or parts.port > 0) and len(link) <= 2000 and not re.search(r'[\s\x00-\x1f\x7f]', link)
    except ValueError:
        good = False
    if not good and not secure_store.is_protected(link):
        raise ApiError(400, 'The link for a new address must be a whole web address, for example https://seller.example/rotate?key=...  Nothing was saved.')
    return link


# A template is what a group of new profiles has in common, typed once (templates.json).  It never holds a machine, a noise seed, a cookie or a login: every profile made from it
# (by the dashboard, app.js "Templates") becomes a PC of its own.  Of the proxy it only says how one is chosen.
TEMPLATES_LIMIT, EXTENSIONS_LIMIT = 200, 50


def _checked_template(t):
    """A template in the form it is stored in, with nothing else in it.  Raises ApiError with a sentence when something in it cannot be used."""
    name, start, typed = _plain_text(t.get('name'), 60), _plain_text(t.get('startUrl'), 2000), _plain_text(t.get('languages'), 200)
    if not name:
        raise ApiError(400, 'The template needs a name.')
    if start and launcher_bat._safe_start_url(start) == 'about:blank':
        raise ApiError(400, 'The start page must be a full address, for example https://example.com/')
    if typed and not profile_rules.valid_language_list([tag.split(';')[0].strip() for tag in typed.split(',')]):
        raise ApiError(400, f'"{typed}" is not a list of languages. Example: de-DE, de, en')
    extensions = t.get('extensions') or []
    if not isinstance(extensions, list) or any(not isinstance(e, str) for e in extensions):
        raise ApiError(400, 'The list of extensions is damaged, so nothing was saved.')
    extensions = [e for e in dict.fromkeys(_plain_text(e, 400) for e in extensions) if e]
    if len(extensions) > EXTENSIONS_LIMIT or any(',' in e for e in extensions):
        raise ApiError(400, 'The browser cannot load an extension from a folder with a comma in its name. Rename the folder first.' if len(extensions) <= EXTENSIONS_LIMIT
                       else f'A template can hold {EXTENSIONS_LIMIT} extensions at most.')
    country = str(t.get('country') or '').strip().upper()
    return {'id': t['id'] if is_valid_profile_id(t.get('id')) else 'tpl-' + uuid.uuid4().hex[:12], 'name': name, 'machine': t['machine'] if t.get('machine') in profile_rules.CATEGORIES else '',
            'proxy': 'free' if t.get('proxy') == 'free' else 'none', 'country': country if t.get('proxy') == 'free' and re.fullmatch('[A-Z]{2}', country) else '',
            'languages': places.clean_accept_language(typed), 'webrtc': profile_rules.webrtc_mode(t.get('webrtc')), 'startUrl': start, 'extensions': extensions,
            'group': _plain_text(t.get('group'), GROUP_LIMIT), 'keepCache': t.get('keepCache') is not False, 'throwAway': t.get('throwAway') is True, 'saver': data_saver.clean(t.get('saver'))}


def load_templates():
    """The stored templates.  What somebody changed in the file by hand is cleaned, or left out when it cannot be used."""
    out, stored = [], app._templates_store.read(default=[])
    for t in stored if isinstance(stored, list) else []:
        try:
            out.append(_checked_template(t))
        except (ApiError, AttributeError):
            continue
    return out


def _checked_proxies(proxies):
    known = {px.get('id') for px in app.load_proxies()}
    for i, px in enumerate(proxies, 1):
        px['ip'], px['port'] = str(px.get('ip') or '').strip(), str(px.get('port') or '').strip()
        problem = app.proxy_address_problem(px['ip'], px['port'])
        if problem and px.get('id') not in known:             # (one that is in the pool already may stay there until it is corrected or deleted)
            raise ApiError(400, f'Proxy {i}: {problem} Nothing was saved.')
        if not isinstance(px.get('id'), str) or not px['id']:
            px['id'] = 'px-' + uuid.uuid4().hex[:12]
        _only_real_https(px)
        for key, limit in (('label', LABEL_LIMIT), ('group', GROUP_LIMIT)):
            _keep_text(px, key, _plain_text(px.get(key), limit))
        _keep_text(px, 'rotateUrl', _checked_link(px.get('rotateUrl')))
    return proxies


def _ids(data, key='ids'):
    ids = data.get(key, [])
    if not isinstance(ids, list) or any(not is_valid_profile_id(i) for i in ids):
        raise ApiError(400, 'Invalid profile id.')
    return ids
