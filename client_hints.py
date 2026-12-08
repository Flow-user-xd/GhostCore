"""The browser-brand list ("Sec-CH-UA" / navigator.userAgentData.brands) exactly as Chromium builds it.

Real Chrome does not choose the GREASE entry at random.  Chromium (components/embedder_support/user_agent_utils.cc)
derives everything from the major version number `seed`:
    brand      "Not" + C[seed % 11] + "A" + C[(seed + 1) % 11] + "Brand"   with C = " ", "(", ":", "-", ".", "/", ")", ";", "=", "?", "_"
    version    ("8", "99", "24")[seed % 3]            (full-version list: that value + ".0.0.0")
    order      the list [GREASE, Chromium, Google Chrome] is permuted by table[seed % 6]: entry i goes to position order[i]
Verified against the real lists of Chrome 120, 124 and 126 and against an untouched Chromium 153 (which, being a Chromium
build without the "Google Chrome" brand, uses the two-entry form: positions {seed % 2, (seed + 1) % 2}).

One function builds the list; the DevTools emulation, the worker shim and the extension fallback all read its result,
so headers and JavaScript can never disagree.
"""

_GREASEY_CHARS = (' ', '(', ':', '-', '.', '/', ')', ';', '=', '?', '_')
_GREASED_VERSIONS = ('8', '99', '24')
_ORDER_3 = ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0))


def grease_brand(major):
    seed = int(major)
    return 'Not' + _GREASEY_CHARS[seed % 11] + 'A' + _GREASEY_CHARS[(seed + 1) % 11] + 'Brand'


def grease_version(major):
    return _GREASED_VERSIONS[int(major) % 3]


def _shuffle(entries, seed):
    n = len(entries)
    if n == 2:
        order = (seed % 2, (seed + 1) % 2)
    elif n == 3:
        order = _ORDER_3[seed % 6]
    else:
        raise ValueError('only 2 or 3 brands are supported')
    out = [None] * n
    for i, e in enumerate(entries):
        out[order[i]] = e
    return out


def brand_lists(major, full_version=None, google_chrome=True):
    """(brands, fullVersionList) as lists of {"brand", "version"} dicts, in the order Chrome sends them."""
    seed = int(major)
    full = str(full_version or f'{seed}.0.0.0')
    gv = grease_version(seed)
    gb = grease_brand(seed)
    short = [{'brand': gb, 'version': gv}, {'brand': 'Chromium', 'version': str(seed)}]
    long_ = [{'brand': gb, 'version': gv + '.0.0.0'}, {'brand': 'Chromium', 'version': full}]
    if google_chrome:
        short.append({'brand': 'Google Chrome', 'version': str(seed)})
        long_.append({'brand': 'Google Chrome', 'version': full})
    return _shuffle(short, seed), _shuffle(long_, seed)


def sec_ch_ua(brands):
    """The Sec-CH-UA header value for a brands list."""
    return ', '.join(f'"{b["brand"]}";v="{b["version"]}"' for b in brands)
