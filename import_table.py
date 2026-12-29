"""Lists of profiles from other programs: a table out of CSV, Excel (.xlsx), JSON, or the text files of AdsPower, and a guess what each column is.

  read(data, name) -> {'kind', 'columns': [names], 'rows': [[texts]], 'fields': [what each column is, '' for unknown], 'cut': rows that were left out}

What becomes a profile is decided on the page, where the person sees every column and can say otherwise (app.js, "Profiles from a list").  A fingerprint from another program is not taken
over: it belongs to another browser on another PC, and would not fit the graphics card, the screen and the version of this one.
"""
import csv
import io
import json
import re
import zipfile
from xml.etree import ElementTree

MOST_ROWS, MOST_COLUMNS, MOST_XML = 1000, 200, 200 * 1024 * 1024

FIELDS = ('name', 'group', 'notes', 'proxy', 'proxyType', 'proxyHost', 'proxyPort', 'proxyUser', 'proxyPassword', 'rotateUrl', 'startUrl', 'site', 'cookies')
# How other programs call these things.  Compared without spaces, dots, dashes and underlines, in small letters.
_NAMES = {
    'name': 'name profilename profile profiletitle title browsername environmentname',
    'group': 'group groupname folder folders foldername project workspace',
    'notes': 'notes note remark remarks comment comments description',
    'proxy': 'proxy proxies proxystring proxyinfo proxyline proxydata fullproxy',
    'proxyType': 'proxytype proxymode proxyprotocol proxyscheme protocol',
    'proxyHost': 'proxyhost proxyip proxyaddress proxyserver host server',
    'proxyPort': 'proxyport port',
    'proxyUser': 'proxyusername proxyuser proxylogin',
    'proxyPassword': 'proxypassword proxypass proxypwd',
    'rotateUrl': 'proxyurl changeipurl proxychangeipurl rotateurl rotationurl refreshurl changeiplink rotatelink proxyrefreshurl',
    'startUrl': 'starturl startpage tab tabs url homepage starturls openurls',
    'site': 'platform site website domainname platformurl',
    'cookies': 'cookie cookies cookiesjson cookiejson cookiestext'}
_FIELD_OF = {word: field for field, words in _NAMES.items() for word in words.split()}
# Only next to an address and a port of their own: elsewhere these are the login of a website (AdsPower), or its name
_WITH_HOST = {'username': 'proxyUser', 'user': 'proxyUser', 'login': 'proxyUser', 'password': 'proxyPassword', 'pass': 'proxyPassword', 'pwd': 'proxyPassword', 'ip': 'proxyHost', 'domain': 'proxyHost', 'type': 'proxyType'}
_ADSPOWER = set('acc_id id name remark tab platform username password fakey cookie proxytype ipchecker proxy proxyurl proxyid ip countrycode regioncode citycode ua resolution group'.split())


class TableError(Exception):
    """The text is a sentence for the person."""


def _word(name):
    return re.sub(r'[\s._\-/()]+', '', str(name)).casefold()


def guess(columns, rows=()):
    """What each column is, by its name; for a list without names, by what stands in it."""
    words = [_word(c) for c in columns]
    fields = [_FIELD_OF.get(w, '') for w in words]
    if 'proxy' not in fields and ('proxyPort' in fields) and ('proxyHost' in fields or 'ip' in words or 'domain' in words):
        fields = [f or (_WITH_HOST.get(w, '') if _WITH_HOST.get(w) not in fields else '') for f, w in zip(fields, words)]
    if not any(fields):
        for i in range(len(columns)):
            cells = [r[i] for r in rows[:20] if i < len(r) and r[i].strip()]
            if not cells:
                continue
            most = lambda look: sum(1 for c in cells if look(c.strip())) * 2 > len(cells)
            kind = ('cookies' if most(lambda c: c[:1] in '[{' and '"domain"' in c) else 'startUrl' if most(lambda c: re.match(r'https?://[^/@]+(/|$)', c) and not re.search(r':\d+$', c))
                    else 'proxy' if most(lambda c: re.search(r'(^|[/@:])[\w.\-]+:\d{2,5}(:|$|@)', c)) else 'name' if most(lambda c: len(c) <= 80) else '')
            if kind and kind not in fields:
                fields[i] = kind
    seen = set()
    return [f if f and not (f in seen or seen.add(f)) else '' for f in fields]                      # the first of two columns that mean the same


def _text(data):
    for mark, coding in ((b'\xef\xbb\xbf', 'utf-8-sig'), (b'\xff\xfe', 'utf-16'), (b'\xfe\xff', 'utf-16')):
        if data.startswith(mark):
            return data.decode(coding, 'replace')
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('cp1252', 'replace')


def _adspower_text(text):
    """AdsPower's text file: "name=...", one below the other; a line of stars between two profiles."""
    records, current, key = [], {}, None
    for line in text.splitlines():
        if re.fullmatch(r'\s*\*{5,}\s*', line):
            records, current, key = records + [current], {}, None
            continue
        m = re.match(r'\s*([a-z_]{2,12})\s*=(.*)$', line)
        if m and m.group(1) in _ADSPOWER:
            key = m.group(1)
            current[key] = m.group(2).strip()
        elif key:
            current[key] += '\n' + line                                                               # cookies.txt in the middle of it
    return [{k: v.strip() for k, v in r.items()} for r in records + [current] if any(v.strip() for v in r.values())]


def _table(records):
    columns = list(dict.fromkeys(k for r in records for k in r))[:MOST_COLUMNS]
    return columns, [[r.get(c, '') for c in columns] for r in records]


def _flat(value, before=''):
    """{'proxy': {'host': 'x'}} -> {'proxy.host': 'x'}; a list stays JSON."""
    out = {}
    for k, v in value.items():
        name = f'{before}{k}'
        if isinstance(v, dict) and len(name) < 60:
            out.update(_flat(v, name + '.'))
        else:
            out[name] = '' if v is None else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return out


def _json(text):
    data = json.loads(text)
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
        data = lists[0] if lists and not ({'name', 'proxy'} & set(data)) else [data]
    records = [_flat(r) for r in data if isinstance(r, dict)] if isinstance(data, list) else []
    if not records:
        raise TableError('There are no profiles in this file.')
    return _table(records)


def _csv(text):
    first = next((line for line in text.splitlines() if line.strip()), '')
    outside = re.sub(r'"[^"]*"', '', first)
    glue = max(',;\t|', key=lambda c: (outside.count(c), c == ','))
    csv.field_size_limit(32 * 1024 * 1024)
    if not outside.count(glue):
        rows = [[line.strip()] for line in text.splitlines() if line.strip()]
    else:
        rows = [r for r in csv.reader(io.StringIO(text, newline=''), delimiter=glue) if any(c.strip() for c in r)]
    return rows


_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def _xlsx(data):
    """The rows of the first sheet that has some."""
    def xml(z, name):
        info = z.getinfo(name)
        if info.file_size > MOST_XML:
            raise TableError('This Excel file is too large. Save it as CSV and take that.')
        return ElementTree.fromstring(z.read(name))
    words = lambda node: ''.join(t.text or '' for t in node.iter(_NS + 't'))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            shared = [words(si) for si in xml(z, 'xl/sharedStrings.xml').iter(_NS + 'si')] if 'xl/sharedStrings.xml' in names else []
            for sheet in sorted((n for n in names if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', n)), key=lambda n: int(re.search(r'\d+', n).group())):
                rows = []
                for row in xml(z, sheet).iter(_NS + 'row'):
                    cells = {}
                    for i, c in enumerate(row.iter(_NS + 'c')):
                        m = re.match('[A-Z]+', c.get('r') or '')
                        at = sum((ord(x) - 64) * 26 ** n for n, x in enumerate(reversed(m.group()))) - 1 if m else i
                        value = c.find(_NS + 'v')
                        text = words(c) if c.get('t') == 'inlineStr' else (value.text or '') if value is not None else ''
                        if c.get('t') == 's' and text.isdigit() and int(text) < len(shared):
                            text = shared[int(text)]
                        elif re.fullmatch(r'\d+\.0', text):
                            text = text[:-2]                                                           # 8000.0: a port
                        if at < MOST_COLUMNS:
                            cells[at] = text
                    if any(v.strip() for v in cells.values()):
                        rows.append([cells.get(i, '') for i in range(max(cells) + 1)])
                if rows:
                    return rows
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, NotImplementedError, RuntimeError, EOFError, OverflowError) as e:
        raise TableError('This Excel file could not be read. Open it in Excel and save it once more, or save it as CSV.') from e
    raise TableError('There is nothing in this Excel file.')


def read(data, name=''):
    """See above.  Raises TableError."""
    if not data.strip():
        raise TableError('The file is empty.')
    if data[:4] == b'PK\x03\x04':
        rows, kind = _xlsx(data), 'Excel'
    elif data[:8] == b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
        raise TableError('This is an old Excel file (.xls). Open it in Excel and save it as .xlsx or CSV.')
    else:
        text = _text(data).replace('\0', '')
        rows, kind = None, 'CSV'
        if text.lstrip()[:1] in ('[', '{'):
            try:
                columns, rows = _json(text)
                rows, kind = [columns] + rows, 'JSON'
            except (ValueError, RecursionError) as e:
                raise TableError('This JSON file is damaged.') from e
        else:
            records = _adspower_text(text) if re.search(r'^\s*(name|remark|proxytype|proxy|cookie|tab)\s*=', text, re.M) else []
            if records:
                columns, rows = _table(records)
                rows, kind = [columns] + rows, 'AdsPower'
        if rows is None:
            try:
                rows = _csv(text)
            except csv.Error as e:
                raise TableError(f'This list could not be read ({e}).') from e
    if not rows:
        raise TableError('There is nothing in this file.')
    head = [str(c).strip() for c in rows[0]]
    if any(guess(head)):
        body = rows[1:]
        if len(_ADSPOWER & {h.lower() for h in head}) >= 8:
            kind = 'AdsPower'
    else:
        head, body = [f'Column {i + 1}' for i in range(max(len(r) for r in rows))], rows
    head = (head + [f'Column {i + 1}' for i in range(len(head), max([len(head)] + [len(r) for r in body[:MOST_ROWS]]))])[:MOST_COLUMNS]
    body = [([str(c) for c in r] + [''] * len(head))[:len(head)] for r in body if any(str(c).strip() for c in r)]
    if not body:
        raise TableError('There are only column names in this file, and no profiles.')
    return {'kind': kind, 'columns': [h or f'Column {i + 1}' for i, h in enumerate(head)], 'rows': body[:MOST_ROWS], 'fields': guess(head, body), 'cut': max(0, len(body) - MOST_ROWS)}
