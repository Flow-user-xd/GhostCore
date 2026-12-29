"""A small client for scripts: it starts and stops GhostCore's profiles, and says where Playwright or Puppeteer find their browsers.
It needs nothing but Python itself.  Copy this file next to your script, or run your script from the GhostCore folder.

    from ghostcore_client import GhostCore

    ghostcore = GhostCore()                                 # GhostCore has to run; its token is found by itself when this file lies in the GhostCore folder
    for profile in ghostcore.profiles():
        print(profile['name'], profile['status'])

    with ghostcore.opened('Shop Berlin') as shop:           # open for this script, and closed again at the end
        with sync_playwright() as pw:
            page = pw.chromium.connect_over_cdp(shop.address).contexts[0].new_page()
            page.goto('https://example.com')

The token: `token=...`, the variable GHOSTCORE_TOKEN, or the file ghostcore.token beside this file or in the current folder.  A script needs no more than a token with the right
"Start, stop and control" (Settings, "Access for scripts").  Another address than http://127.0.0.1:3000: `address=...` or GHOSTCORE_URL.
"""
import contextlib
import json
import os
import time
import urllib.error
import urllib.request
from typing import NamedTuple, Optional


class GhostCoreError(Exception):
    """What went wrong, as a sentence.  `status`: of the answer, 0 when there was none.  `ask`: the start waits for a person ('country', 'killswitch') or for a password ('password')."""

    def __init__(self, text, status=0, ask=None):
        super().__init__(text)
        self.status, self.ask = status, ask


class Opened(NamedTuple):
    """An open profile.  `address`: for connect_over_cdp (Playwright) or browserURL (Puppeteer); None when it is open without an automation port."""
    id: str
    name: str
    address: Optional[str]
    was_open: bool


class GhostCore:
    def __init__(self, token=None, address=None):
        self.address = (address or os.environ.get('GHOSTCORE_URL') or 'http://127.0.0.1:3000').rstrip('/')
        self.token = token or os.environ.get('GHOSTCORE_TOKEN') or self._stored_token()

    @staticmethod
    def _stored_token():
        for folder in (os.path.dirname(os.path.abspath(__file__)), os.getcwd()):
            try:
                with open(os.path.join(folder, 'ghostcore.token'), encoding='utf-8') as f:
                    return f.read().strip()
            except OSError:
                pass
        raise GhostCoreError('No token: give one with token=..., set GHOSTCORE_TOKEN, or put this file into the GhostCore folder.')

    def call(self, path, body=None, seconds=60):
        """One call of the API (see README.md, "The API"): the answer as a dict.  `body`: makes it a POST."""
        request = urllib.request.Request(self.address + path, None if body is None else json.dumps(body).encode('utf-8'), {'X-GhostCore-Token': self.token, 'Content-Type': 'application/json'})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))                     # (this PC, never through a proxy of the system)
        try:
            with opener.open(request, timeout=seconds) as answer:
                return json.loads(answer.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            try:
                said = json.loads(e.read().decode('utf-8'))
            except ValueError:
                said = {}
            raise GhostCoreError(said.get('error') or f'GhostCore answered with an error ({e.code}).', e.code, said.get('ask')) from None
        except OSError as e:
            raise GhostCoreError(f'GhostCore does not answer at {self.address}. Does it run?') from e

    def profiles(self):
        """[{'id', 'name', 'group', 'status', ...}]: `status` is running, starting or stopped."""
        return self.call('/api/profiles')['profiles']

    def find(self, who):
        """The profile with this id or name."""
        everyone = self.profiles()
        found = [p for p in everyone if p['id'] == who] or [p for p in everyone if p['name'] == who]
        if len(found) != 1:
            raise GhostCoreError(f'{len(found)} profiles are called "{who}". Use the id: {", ".join(p["id"] for p in found)}.' if found else f'There is no profile "{who}".', 404)
        return found[0]

    def start(self, who, automation=True, password=None, accept=None, seconds=120):
        """Open a profile and wait until its browser is there; returns an Opened.  `automation`: with a port for Playwright or Puppeteer.  `password`: of a profile that has one.
        `accept`: a yes to a question a start waits for (GhostCoreError.ask); not possible with a token that has limited rights."""
        profile, end = self.find(who), time.time() + seconds
        asked = {'id': profile['id'], 'automation': bool(automation), **({'password': password} if password else {}), **({'accept': accept} if accept else {})}
        answer = self.call('/api/profiles/launch', asked)
        if answer.get('hint'):
            raise GhostCoreError(answer['hint'], 409)
        while not answer.get('alreadyRunning'):
            now = self.call('/api/profiles/active')
            failed = now['errors'].get(profile['id'])
            if failed:
                raise GhostCoreError(failed['text'], 409, failed.get('ask'))
            if profile['id'] in now['activePids'] and profile['id'] not in now['launching']:
                break
            if time.time() > end:
                raise GhostCoreError(f'"{profile["name"]}" did not open within {seconds} seconds.')
            time.sleep(0.3)
        return Opened(profile['id'], profile['name'], answer.get('wsEndpoint'), answer.get('alreadyRunning') is True)

    def stop(self, who):
        """Close a profile the way a click on the X does: cookies and logins are kept."""
        self.call('/api/profiles/stop', {'id': who.id if isinstance(who, Opened) else self.find(who)['id']})

    @contextlib.contextmanager
    def opened(self, who, **how):
        """`with ghostcore.opened('Shop') as shop:` - see start().  A profile that was open before stays open."""
        profile = self.start(who, **how)
        try:
            yield profile
        finally:
            if not profile.was_open:
                self.stop(profile)
