"""The kill switch: a rule in the Windows Firewall that lets the browser engine talk to this PC only.

A profile with a proxy reaches the internet through GhostCore's bridge, and the bridge is on this PC.  Whatever else that browser might try one day, a new engine version, an
extension, a fault, would go out from this PC's own address.  With the rule Windows itself refuses it.

Profiles without a proxy need the direct way.  They are started from a copy of the same program under another name (direct_engine), which the rule does not name.

Changing the firewall needs administrator rights, so Windows asks the person each time (switch_rule).  Looking does not: the rules are read from the registry, where every user may
read them and where they are written the same way in every language of Windows.  Whether Windows really applies the rule is not believed but tried (try_direct).
Names are not covered: Windows looks them up in a service of its own.  A browser behind a proxy never asks it (stealth_engine.bridge_switches).
"""
import filecmp
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import tempfile

import cdp_client
import cdp_pipe

WINDOWS = sys.platform == 'win32'
DIRECT_NAME = 'chrome_direct.exe'
RULE_NAME = 'GhostCore kill switch'
# Everything except this PC itself (127.x.x.x and ::1)
ELSEWHERE = ('0.0.0.1-126.255.255.255', '128.0.0.0-255.255.255.255', '::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff')
NOWHERE = '192.0.2.1'                       # an address set aside for documentation (RFC 5737): it belongs to nobody

_POLICY = r'SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy'
_GROUP_POLICY = r'SOFTWARE\Policies\Microsoft\WindowsFirewall'
_NETWORKS = {'StandardProfile': 'private', 'PublicProfile': 'public', 'DomainProfile': 'domain'}


class FirewallError(Exception):
    """The text is meant for the person.  `refused`: they said no to the question of Windows.  `detail`: for the log."""

    def __init__(self, text, refused=False, detail=''):
        super().__init__(text)
        self.refused, self.detail = refused, detail


# ---------------------------------------------------------------------------------------------- reading
def _stored_rules():
    """Every rule as Windows keeps it: 'v2.32|Action=Block|Active=TRUE|Dir=Out|RA4=...|App=C:\\...|Name=...|'."""
    import winreg
    out = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _POLICY + r'\FirewallRules') as key:
        while True:
            try:
                value = winreg.EnumValue(key, len(out))[1]
            except OSError:
                return out
            out.append(value if isinstance(value, str) else '')


def _read_number(path, name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def parse_rule(text):
    """{field: [values]} of one stored rule."""
    fields = {}
    for part in str(text).split('|')[1:]:
        name, sign, value = part.partition('=')
        if sign:
            fields.setdefault(name, []).append(value)
    return fields


def _range(text, version):
    """(first, last) of one address entry as numbers; None for what it does not know (LocalSubnet ...)."""
    try:
        if '-' in text:
            first, last = (ipaddress.ip_address(p.strip()) for p in text.split('-', 1))
        else:
            net = ipaddress.ip_network(text.strip(), strict=False)
            first, last = net[0], net[-1]
    except ValueError:
        return None
    return (int(first), int(last)) if first.version == last.version == version else None


def _covers(entries, wanted, version):
    """Do these entries together contain every address of `wanted`?"""
    ranges = sorted(r for r in (_range(e, version) for e in entries) if r)
    for first, last in (_range(w, version) for w in wanted):
        for a, b in ranges:
            if a <= first <= b:
                first = b + 1
        if first <= last:
            return False
    return True


# Fields that make a rule apply to a part of the connections only: ports, own addresses, interfaces, services, users, packages ...
_LIMITS = ('LPort', 'RPort', 'LA4', 'LA6', 'IF', 'Svc', 'LUAuth', 'LUOwn', 'RUAuth', 'RMAuth', 'AppPkgId', 'Security', 'ICMP', 'NNm')


def _same_program(stored, engine):
    return os.path.normcase(os.path.normpath(os.path.expandvars(stored))) == os.path.normcase(os.path.normpath(engine))


def is_block(rule, engine):
    """Does this rule (parse_rule) stop everything this program could send to another computer?"""
    return (rule.get('Action') == ['Block'] and rule.get('Active') == ['TRUE'] and rule.get('Dir') == ['Out'] and not any(field.startswith(_LIMITS) for field in rule)
            and any(_same_program(app, engine) for app in rule.get('App', []))
            and rule.get('Protocol', ['256']) in (['256'], ['Any'])
            and ('Profile' not in rule or {'Domain', 'Private', 'Public'} <= set(rule['Profile']))
            and ('RA4' not in rule and 'RA6' not in rule                                                            # any address at all
                 or _covers(rule.get('RA4', []), ELSEWHERE[:2], 4) and _covers(rule.get('RA6', []), ELSEWHERE[2:], 6)))


def rule_name(engine):
    return f'{RULE_NAME} ({os.path.dirname(engine)})'


def blocks(engine):
    """Is there a rule that lets this program talk to this PC only?"""
    if not WINDOWS or not engine:
        return False
    try:
        return any(is_block(parse_rule(text), engine) for text in _stored_rules())
    except OSError:
        return False


def own_rule(engine):
    """The rule with our name as Windows keeps it, whatever it says by now, or ''."""
    if not WINDOWS or not engine:
        return ''
    try:
        return next((text for text in _stored_rules() if parse_rule(text).get('Name') == [rule_name(engine)]), '')
    except OSError:
        return ''


def in_the_way(engine):
    """Does this program lose its connection to the internet, or a part of it?  True for the kill switch, and for a rule with its name that is not (any more) as it should be:
    a profile without a proxy has to start from the copy then too."""
    return blocks(engine) or parse_rule(own_rule(engine)).get('Active') == ['TRUE']


def switched_off_for():
    """For which kinds of network the Windows Firewall is switched off: ['private', 'public', 'domain'], usually none."""
    if not WINDOWS:
        return []
    out = []
    for profile, name in _NETWORKS.items():
        wanted = _read_number(rf'{_GROUP_POLICY}\{profile}', 'EnableFirewall')
        if (wanted if wanted is not None else _read_number(rf'{_POLICY}\{profile}', 'EnableFirewall')) == 0:
            out.append(name)
    return out


# ---------------------------------------------------------------------------------------------- changing
def rule_command(engine, on, exists):
    """What netsh gets.  One command, so Windows asks once."""
    name = f'name="{rule_name(engine)}"'
    if not on:
        return f'advfirewall firewall delete rule {name}'
    what = (f'action=block enable=yes profile=any program="{engine}" remoteip={",".join(ELSEWHERE)} '
            'description="Lets the browser of GhostCore talk to this PC only, so that profiles with a proxy cannot go around it. Switch it off in GhostCore, on the Settings page."')
    return f'advfirewall firewall set rule {name} new {what}' if exists else f'advfirewall firewall add rule {name} dir=out {what}'


def _system_program(name):
    """Full path of a program of Windows itself.  (Not over the environment: any program may set that, and what is started here gets administrator rights.)"""
    import ctypes
    text = ctypes.create_unicode_buffer(300)
    ctypes.windll.kernel32.GetSystemDirectoryW(text, 300)
    return os.path.join(text.value, name)


def run_as_administrator(program, arguments, seconds=60):
    """Start a program with administrator rights and wait for it; returns its exit code.  Windows asks the person first; their "no" is a FirewallError with refused=True."""
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):                                    # SHELLEXECUTEINFOW
        _fields_ = [('size', wintypes.DWORD), ('mask', wintypes.ULONG), ('window', wintypes.HWND), ('verb', wintypes.LPCWSTR), ('file', wintypes.LPCWSTR),
                    ('parameters', wintypes.LPCWSTR), ('folder', wintypes.LPCWSTR), ('show', ctypes.c_int), ('instance', wintypes.HINSTANCE), ('list', ctypes.c_void_p),
                    ('cls', wintypes.LPCWSTR), ('key', wintypes.HKEY), ('hotkey', wintypes.DWORD), ('icon', wintypes.HANDLE), ('process', wintypes.HANDLE)]
    shell, k32, ole = ctypes.WinDLL('shell32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True), ctypes.WinDLL('ole32')
    k32.WaitForSingleObject.argtypes, k32.GetExitCodeProcess.argtypes, k32.CloseHandle.argtypes = [wintypes.HANDLE, wintypes.DWORD], [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)], [wintypes.HANDLE]
    begun = ole.CoInitializeEx(None, 0x6)                             # (what ShellExecuteEx asks of the thread that calls it)
    try:
        info = Info(verb='runas', file=program, parameters=arguments, show=0, mask=0x540)        # no window; keep the process, do not come back early, no error box
        info.size = ctypes.sizeof(info)
        if not shell.ShellExecuteExW(ctypes.byref(info)):
            code = ctypes.get_last_error()
            raise FirewallError('You said no to the question of Windows, so nothing was changed.' if code == 1223 else f'Windows did not start its firewall program (error {code}).', refused=code == 1223)
        if not info.process:
            raise FirewallError('Windows did not start its firewall program.')
        try:
            if k32.WaitForSingleObject(info.process, int(seconds * 1000)) != 0:
                raise FirewallError('The firewall program of Windows did not finish in time.')
            code = wintypes.DWORD()
            k32.GetExitCodeProcess(info.process, ctypes.byref(code))
            return code.value
        finally:
            k32.CloseHandle(info.process)
    finally:
        if begun in (0, 1):
            ole.CoUninitialize()


def _what_netsh_says(program, arguments):
    """Windows does not let us read what the program with administrator rights said.  Without them it says at once what it does not understand about a command; about a good one it
    only says that it needs the rights."""
    try:
        said = subprocess.run(f'"{program}" {arguments}', stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15, creationflags=0x08000000, encoding='oem', errors='replace').stdout
    except (OSError, ValueError, LookupError, subprocess.SubprocessError):
        return ''
    return ' '.join(said.split())[:300]


def problem_with(engine):
    """Why the kill switch cannot be used with this engine, or ''."""
    if not WINDOWS:
        return 'The kill switch works with the Windows Firewall, so only on Windows.'
    if re.search(r'["%]', engine):
        return 'The kill switch cannot be used here, because the name of the GhostCore folder contains a % or a quotation mark.'
    return ''


def switch_rule(engine, on, run=None):
    """Put the rule in place, or take it away.  Raises FirewallError when that did not happen."""
    if problem_with(engine):
        raise FirewallError(problem_with(engine))
    exists = bool(own_rule(engine))
    if on and blocks(engine) or not on and not exists:
        return
    program, arguments = _system_program('netsh.exe'), rule_command(engine, on, exists)
    code = (run or run_as_administrator)(program, arguments)
    now = own_rule(engine)
    if on and now and not blocks(engine):
        raise FirewallError('The rule was written, but Windows changed it, so it does not cover everything. Turn it off again.', detail=f'exit code {code}, the rule is: {now}')
    if blocks(engine) != on or bool(now) != on:
        raise FirewallError(f'Windows did not accept the change (code {code}). The firewall may be managed by another security program or by an organisation.',
                            detail=f'netsh {arguments} -> {code}: {_what_netsh_says(program, arguments)}')


# ---------------------------------------------------------------------------------------------- the way for profiles without a proxy
def direct_engine(engine):
    """The same browser under another name, next to the original (it needs the files there).  Made when it is missing or from an older engine."""
    copy = os.path.join(os.path.dirname(engine), DIRECT_NAME)
    filecmp.clear_cache()                                    # (it remembers results by size and date, and a file can change twice within one tick of the clock)
    if not (os.path.isfile(copy) and os.path.getsize(copy) == os.path.getsize(engine) and filecmp.cmp(engine, copy, shallow=False)):
        shutil.copy(engine, copy + '.new')
        os.replace(copy + '.new', copy)
    return copy


# ---------------------------------------------------------------------------------------------- does it work?
REFUSED = 'net::ERR_NETWORK_ACCESS_DENIED'
NO_NETWORK = ('net::ERR_INTERNET_DISCONNECTED', 'net::ERR_ADDRESS_UNREACHABLE', 'net::ERR_NETWORK_CHANGED', 'net::ERR_NETWORK_IO_SUSPENDED')


def try_direct(engine, seconds=5.0):
    """Let the browser, without a window and with an empty profile, try one direct connection to an address that belongs to nobody.
    'refused': Windows did not let it out; 'open': nobody stopped it; 'offline': this PC has no network, so it cannot be told."""
    folder = tempfile.mkdtemp(prefix='gc_firewall_')
    options = {'creationflags': 0x08000000} if WINDOWS else {}                                                          # CREATE_NO_WINDOW
    proc = line = None
    try:
        proc, line = cdp_pipe.start([engine, f'--user-data-dir={folder}', '--headless=new', '--no-startup-window', '--do-not-de-elevate', '--no-proxy-server', '--no-first-run',
                                     '--no-default-browser-check', '--disable-extensions', '--disable-background-networking', '--disable-sync', '--disable-breakpad',
                                     '--disable-component-update', '--disable-domain-reliability', '--no-pings'], keep=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
        cdp_client.wait_for_browser(line, proc, folder, 25.0)
        with cdp_client.CdpConnection(line, timeout=15) as c:
            page = c.call('Target.createTarget', {'url': 'about:blank'})['targetId']
            session = c.call('Target.attachToTarget', {'targetId': page, 'flatten': True})['sessionId']
            try:
                said = c.call('Page.navigate', {'url': f'http://{NOWHERE}/'}, timeout=seconds, session=session).get('errorText') or ''
            except cdp_client.CdpError:
                if line.closed.is_set():
                    raise
                said = ''                                                                                               # still waiting for an answer from nobody
        return 'refused' if said == REFUSED else 'offline' if said in NO_NETWORK else 'open'
    except (OSError, cdp_client.CdpError) as e:
        raise FirewallError(f'The test could not be made: {getattr(e, "strerror", None) or e}') from e
    finally:
        if proc is not None:
            cdp_client.close_browser(line, proc.pid, timeout=8)
            line.close()
            if proc.poll() is None:
                cdp_client.kill_process_tree(proc.pid)
        shutil.rmtree(folder, ignore_errors=True)
