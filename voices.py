"""The voices for reading aloud that a profile shows (speechSynthesis.getVoices in a page).

An ordinary Chrome on Windows lists the voices Windows comes with, and after them the 19 network voices of Google's own speech extension.  The portable engine has only the first
part, and that part is the one of this PC: "Microsoft David - English (United States)" in a profile that is German in every other way.

GhostCore's extension therefore offers voices of its own, with the browser's own means (manifest key "tts_engine"): a page gets real voice objects, not things made by a script.
  * Google's 19, always, as Chrome has them.
  * The ones Windows has for the profile's language, when this PC has others.  Only then the page script has something to do: it leaves this PC's own voices out (inject.js).

What is read aloud with such a voice is spoken by a voice of this PC (background.js of the extension); nothing is sent to Google.
"""

# As in Chromium's own source, chrome/browser/resources/network_speech_synthesis/mv3/manifest.json (Chrome 158): names, languages and order.
GOOGLE = (
    ('Google Deutsch', 'de-DE'), ('Google US English', 'en-US'), ('Google UK English Female', 'en-GB'), ('Google UK English Male', 'en-GB'), ('Google español', 'es-ES'),
    ('Google español de Estados Unidos', 'es-US'), ('Google français', 'fr-FR'), ('Google हिन्दी', 'hi-IN'), ('Google Bahasa Indonesia', 'id-ID'), ('Google italiano', 'it-IT'),
    ('Google 日本語', 'ja-JP'), ('Google 한국의', 'ko-KR'), ('Google Nederlands', 'nl-NL'), ('Google polski', 'pl-PL'), ('Google português do Brasil', 'pt-BR'),
    ('Google русский', 'ru-RU'), ('Google 普通话（中国大陆）', 'zh-CN'), ('Google 粤語（香港）', 'zh-HK'), ('Google 國語（臺灣）', 'zh-TW'),
)

# What Windows 10 and 11 install with a language, in the order of the registry (HKLM\SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens), which is the browser's order too.
# The second part is written exactly as Windows writes it, oddities included.
_WINDOWS = {
    'ar-EG': ('Arabic (Egypt)', 'Hoda'), 'ar-SA': ('Arabic (Saudi)', 'Naayf'), 'bg-BG': ('Bulgarian (Bulgaria)', 'Ivan'), 'ca-ES': ('Catalan (Catalan)', 'Herena'),
    'cs-CZ': ('Czech (Czech Republic)', 'Jakub'), 'da-DK': ('Danish (Denmark)', 'Helle'), 'de-DE': ('German (Germany)', 'Hedda', 'Katja', 'Stefan'), 'el-GR': ('Greek (Greece)', 'Stefanos'),
    'en-AU': ('English (Australia)', 'Catherine', 'James'), 'en-CA': ('English (Canada)', 'Linda', 'Richard'), 'en-GB': ('English (United Kingdom)', 'George', 'Hazel', 'Susan'),
    'en-IE': ('English (Ireland)', 'Sean'), 'en-IN': ('English (India)', 'Heera', 'Ravi'), 'en-US': ('English (United States)', 'David', 'Mark', 'Zira'),
    'es-ES': ('Spanish (Spain)', 'Helena', 'Laura', 'Pablo'), 'es-MX': ('Spanish (Mexico)', 'Raul', 'Sabina'), 'fi-FI': ('Finnish (Finland)', 'Heidi'),
    'fr-CA': ('French (Canada)', 'Caroline', 'Claude', 'Nathalie'), 'fr-FR': ('French (France)', 'Hortense', 'Julie', 'Paul'), 'he-IL': ('Hebrew (Israel)', 'Asaf'),
    'hi-IN': ('Hindi (India)', 'Hemant', 'Kalpana'), 'hr-HR': ('Croatian (Croatia)', 'Matej'), 'hu-HU': ('Hungarian (Hungary)', 'Szabolcs'), 'id-ID': ('Indonesian (Indonesia)', 'Andika'),
    'it-IT': ('Italian (Italy)', 'Cosimo', 'Elsa'), 'ja-JP': ('Japanese (Japan)', 'Ayumi', 'Haruka', 'Ichiro', 'Sayaka'), 'ko-KR': ('Korean (Korean)', 'Heami'), 'ms-MY': ('Malay (Malaysia)', 'Rizwan'),
    'nb-NO': ('Norwegian (Bokmål)', 'Jon'), 'nl-NL': ('Dutch (Netherlands)', 'Frank'), 'pl-PL': ('Polish (Poland)', 'Adam', 'Paulina'), 'pt-BR': ('Portuguese (Brazil)', 'Daniel', 'Maria'),
    'pt-PT': ('Portuguese (Portugal)', 'Helia'), 'ro-RO': ('Romanian (Romania)', 'Andrei'), 'ru-RU': ('Russian (Russia)', 'Irina', 'Pavel'), 'sk-SK': ('Slovak (Slovakia)', 'Filip'),
    'sl-SI': ('Slovenian (Slovenia)', 'Lado'), 'sv-SE': ('Swedish', 'Bengt'), 'ta-IN': ('Tamil (India)', 'Valluvar'), 'th-TH': ('Thai (Thailand)', 'Pattara'), 'tr-TR': ('Turkish (Turkey)', 'Tolga'),
    'vi-VN': ('Vietnamese (Vietnam)', 'An'), 'zh-CN': ('Chinese (Simplified, PRC)', 'Huihui', 'Kangkang', 'Yaoyao'), 'zh-HK': ('Chinese (Traditional, Hong Kong S.A.R.)', 'Danny', 'Tracy'),
    'zh-TW': ('Chinese (Traditional, Taiwan)', 'Hanhan', 'Yating', 'Zhiwei'),
}
# Languages whose countries share one Windows: people in Austria use the German one, in Argentina the Mexican one.
_USUAL = {'ar': 'ar-SA', 'de': 'de-DE', 'en': 'en-US', 'es': 'es-MX', 'fr': 'fr-FR', 'no': 'nb-NO', 'nn': 'nb-NO', 'pt': 'pt-PT', 'zh': 'zh-CN', 'iw': 'he-IL', 'in': 'id-ID'}
_BRITISH = ('en-NZ', 'en-ZA', 'en-SG', 'en-MY', 'en-PK', 'en-LK', 'en-KE', 'en-NG')          # English that uses the British Windows
# What a voice may announce.  The browser takes only six words here; with any other one it refuses the whole extension, and with it the protection of the pages.
_EVENTS = {True: ['start', 'end', 'error'], False: ['start', 'end', 'word', 'sentence', 'error']}


def _language(tag):
    """'de-DE' for 'de-AT;q=0.9': the language of the Windows that somebody with this browser language most likely has, '' when Windows has no voice in it."""
    parts = str(tag or '').split(';')[0].strip().split('-')
    base, region = parts[0].lower(), next((p.upper() for p in parts[1:] if len(p) == 2), '')
    if base == 'zh' and not region and any(p.lower() == 'hant' for p in parts[1:]):
        region = 'TW'
    exact = f'{base}-{region}'
    if exact in _WINDOWS:
        return exact
    if exact in _BRITISH:
        return 'en-GB'
    if base in _USUAL:
        return _USUAL[base]
    return next((known for known in _WINDOWS if known.split('-')[0] == base), '')


def windows_voices(tag):
    """[(name, language)] of the voices a Windows in this language comes with; [] when Microsoft has none for it."""
    language = _language(tag)
    place, *names = _WINDOWS.get(language, ('',))
    return [(f'Microsoft {name} - {place}', language) for name in names]


def _fit(tag, own):
    """Would a visitor with this browser language have voices like these?  own: [(name, language)], the default one first."""
    wanted, have = _language(tag), {language for _name, language in own}
    if not wanted or wanted.startswith('en-'):                  # no voice for that language: Windows then has the English ones; and American ones are common everywhere English is spoken
        return have <= {'en-US', wanted or 'en-GB'}
    return own[0][1] == wanted and have <= {wanted, 'en-US'}


def for_profile(tag, own):
    """What the extension of a profile offers, and what pages may see: ([(name, language, network voice?)], names or None).

    tag: the first language of the profile.  own: this PC's voices as [(name, language)], the default one first; None when nobody knows them (then they are left as they are).
    The second value is None when nothing has to be hidden; else the names of the Windows voices a page may see, in their order."""
    network = [(name, language, True) for name, language in GOOGLE]
    if own is None or (own and _fit(tag, own)):
        return network, None
    wanted, have = windows_voices(tag) or windows_voices('en-US'), {name for name, _language in own}
    return [(name, language, False) for name, language in wanted if name not in have] + network, [name for name, _language in wanted] if own else None


def manifest_entry(offered):
    """The value of "tts_engine" in the extension's manifest for what for_profile() returned."""
    return {'voices': [{'voice_name': name, 'lang': language, 'remote': remote, 'event_types': _EVENTS[remote]} for name, language, remote in offered]}
