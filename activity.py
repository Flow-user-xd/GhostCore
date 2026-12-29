"""What GhostCore remembers about the use of profiles (activity.json next to server.py):

  traffic   how many bytes went through each profile and each proxy, per month and in all.  Counted in the proxy bridge: what travels between this PC and the proxy, in both
            directions, which is what sellers of proxies count too (some add a few per cent for the network's own overhead).
  exits     the address and the country each profile came out at when it was started the last time.  A jump to another country, or two profiles at one address, is a
            frequent reason why a website asks for a security check.
  used      when the browser of each profile was opened and closed the last time, and how often it was opened; `since`: when this record began.

No websites, no pages, no passwords.  The user name of a proxy often holds the customer number, so only a fingerprint of it is kept.
"""
import hashlib
import ipaddress
import threading
import time

import store

MONTHS_KEPT = 13                 # one year back, and the month that is running
SAVE_EVERY = 30.0                # seconds; what is counted in between is lost only when GhostCore is killed
SHARED_DAYS = 90                 # an address another profile used longer ago than this says nothing any more


def proxy_key(proxy):
    """Stands for one proxy login: 'host:port', plus a fingerprint of the user name when there is one."""
    ip, port, user = (str(proxy.get(k) or '').strip() for k in ('ip', 'port', 'username'))
    ip = ip.strip('[]').lower()
    if not ip:
        return ''
    return f"{'[' + ip + ']' if ':' in ip else ip}:{port}" + ('#' + hashlib.sha256(user.encode('utf-8')).hexdigest()[:12] if user else '')


def _pair(value):
    """[down, up] as two whole numbers, or None."""
    if isinstance(value, list) and len(value) == 2 and all(isinstance(n, (int, float)) and not isinstance(n, bool) and 0 <= n < 1e18 for n in value):
        return [int(value[0]), int(value[1])]
    return None


def _text(value, limit=80):
    return str(value or '')[:limit]


def _number(value):
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1e11 else 0


class Activity:
    """`path` None: nothing is read or written (for a program that runs beside the server; two writers would undo each other's numbers)."""

    def __init__(self, path, logger=None):
        self._store = store.get_store(path, logger) if path else None
        self._logger = logger
        self._lock = threading.RLock()
        self._data = None
        self._changed = False
        self._saved = time.time()

    # ------------------------------------------------------------------ the file
    def keep_in(self, path):
        """From now on everything is read from this file and written to it."""
        with self._lock:
            self._store, self._data, self._changed, self._saved = store.get_store(path, self._logger), None, False, time.time()

    def _loaded(self):
        """What is known, read once (the caller holds the lock).  Whatever does not have the right form is left out."""
        if self._data is not None:
            return self._data
        try:
            raw = self._store.read(default={}) if self._store else {}
        except store.StoreError as e:                   # held by another program: start empty, but do not write over the file before it could be read
            if self._logger:
                self._logger.warning(f'[Activity] {e}')
            return {'since': int(time.time()), 'profiles': {}, 'proxies': {}, 'exits': {}, 'used': {}}
        raw = raw if isinstance(raw, dict) else {}
        data = {'since': _number(raw.get('since')) or int(time.time()), 'profiles': {}, 'proxies': {}, 'exits': {}, 'used': {}}
        if data['since'] != raw.get('since'):
            self._changed, self._saved = True, 0.0             # (written with the next beat: what happens from now on must not look like something from before)
        for group in ('profiles', 'proxies'):
            for name, entry in (raw.get(group) if isinstance(raw.get(group), dict) else {}).items():
                total = _pair(entry.get('total')) if isinstance(entry, dict) else None
                if total is None:
                    continue
                months = entry.get('months') if isinstance(entry.get('months'), dict) else {}
                data[group][name] = {'since': _number(entry.get('since')), 'total': total, 'months': {str(m)[:7]: p for m, p in ((m, _pair(p)) for m, p in months.items()) if p}}
        for name, e in (raw.get('exits') if isinstance(raw.get('exits'), dict) else {}).items():
            if isinstance(e, dict) and e.get('ip'):
                data['exits'][name] = {'ip': _text(e['ip'], 45), 'countryCode': _text(e.get('countryCode'), 2), 'country': _text(e.get('country')), 'city': _text(e.get('city')),
                                       'network': _text(e.get('network')), 'networkKind': e.get('networkKind') if e.get('networkKind') in tuple(NETWORKS) else '',
                                       'proxy': _text(e.get('proxy'), 300), 'at': _number(e.get('at')), **{k: _number(e.get(k)) for k in ('moves', 'jumps', 'turns')}}
        for name, e in (raw.get('used') if isinstance(raw.get('used'), dict) else {}).items():
            if isinstance(e, dict) and _number(e.get('opened')):
                data['used'][name] = {k: _number(e.get(k)) for k in ('opened', 'closed', 'times')}
        self._data = data
        return data

    def save(self, force=True):
        """Write the file when something changed (force=False: at most every SAVE_EVERY seconds)."""
        with self._lock:
            if not self._changed or self._data is None or self._store is None or (not force and time.time() - self._saved < SAVE_EVERY):
                return
            oldest = sorted({m for group in ('profiles', 'proxies') for e in self._data[group].values() for m in e['months']})[-MONTHS_KEPT:]
            for group in ('profiles', 'proxies'):
                for e in self._data[group].values():
                    e['months'] = {m: p for m, p in e['months'].items() if m in oldest}
            self._saved = time.time()
            try:
                self._store.write(self._data, backups=False)           # it changes all day long: a row of backups would only wear out the disk
                self._changed = False
            except store.StoreError:                                   # (the store has written the reason into the log) tried again next time
                pass

    # ------------------------------------------------------------------ traffic
    def add(self, profile_id, proxy, down, up):
        """`down` and `up` bytes went through this proxy (see proxy_key) for this profile.  Either may be empty."""
        month = time.strftime('%Y-%m')
        with self._lock:
            data = self._loaded()
            for group, name in (('profiles', profile_id), ('proxies', proxy)):
                if not name:
                    continue
                entry = data[group].setdefault(name, {'since': int(time.time()), 'total': [0, 0], 'months': {}})
                for pair in (entry['total'], entry['months'].setdefault(month, [0, 0])):
                    pair[0] += int(down)
                    pair[1] += int(up)
            self._changed = True

    def traffic(self, group, name):
        """{'month': [down, up], 'total': [down, up], 'since': time} of a profile ('profiles', its id) or a proxy ('proxies', its key); None when nothing was counted."""
        with self._lock:
            entry = self._loaded()[group].get(name)
            if entry is None:
                return None
            return {'month': list(entry['months'].get(time.strftime('%Y-%m'), [0, 0])), 'total': list(entry['total']), 'since': entry['since']}

    def all_traffic(self, group):
        """{name: what traffic() says} of every profile or every proxy."""
        with self._lock:
            return {name: self.traffic(group, name) for name in self._loaded()[group]}

    def reset(self, profiles=(), proxies=(), everything=False):
        """Start counting from zero again."""
        with self._lock:
            data = self._loaded()
            for group, names in (('profiles', profiles), ('proxies', proxies)):
                for name in list(data[group]) if everything else names:
                    data[group].pop(name, None)
            self._changed = True
        self.save()

    # ------------------------------------------------------------------ where profiles come out
    def last_exit(self, profile_id):
        with self._lock:
            e = self._loaded()['exits'].get(profile_id)
            return dict(e) if e else None

    def all_exits(self):
        """{profile id: {'ip', 'countryCode', 'country', 'city', 'network', 'networkKind', 'at'}}"""
        with self._lock:
            return {name: {k: e[k] for k in ('ip', 'countryCode', 'country', 'city', 'network', 'networkKind', 'at')} for name, e in self._loaded()['exits'].items()}

    def forget_exits(self):
        with self._lock:
            self._loaded()['exits'].clear()
            self._changed = True
        self.save()

    def came_out(self, profile_id, place):
        """The profile was started and comes out there: {'ip', 'countryCode', 'country', 'city', 'network', 'networkKind', 'proxy'}."""
        with self._lock:
            before, data = self.last_exit(profile_id) or {}, self._loaded()
            kind = exit_change(before, place)[0] if before else ''
            other = before.get('networkKind') and place.get('networkKind') and before['networkKind'] != place['networkKind']
            data['exits'][profile_id] = {**{k: _text(place.get(k), 300) for k in ('ip', 'countryCode', 'country', 'city', 'network', 'networkKind', 'proxy')}, 'at': int(time.time()),
                                         'moves': before.get('moves', 0) + 1 if kind else 0, 'jumps': before.get('jumps', 0) + 1 if kind == 'country' else 0,
                                         'turns': before.get('turns', 0) + 1 if other else 0}
            self._changed = True
        self.save()

    def same_exit(self, profile_id, ip):
        """The other profiles that came out at this address the last time: [(profile id, when)], newest first."""
        place, oldest = _network(ip), time.time() - SHARED_DAYS * 86400
        with self._lock:
            found = [(name, e['at']) for name, e in self._loaded()['exits'].items() if name != profile_id and e['at'] > oldest and _network(e['ip']) == place]
        return sorted(found, key=lambda f: -f[1])

    # ------------------------------------------------------------------ when profiles are used
    def opened(self, profile_id):
        with self._lock:
            before, data = self._loaded()['used'].get(profile_id) or {}, self._loaded()
            data['used'][profile_id] = {'opened': int(time.time()), 'closed': 0, 'times': before.get('times', 0) + 1}
            self._changed = True
        self.save()

    def closed(self, profile_id):
        """Its browser is gone.  Written with the next save: nothing is lost that opened() has not stored."""
        with self._lock:
            entry = self._loaded()['used'].get(profile_id)
            if entry:
                entry['closed'] = int(time.time())
                self._changed = True

    def since(self):
        with self._lock:
            return self._loaded()['since']

    def all_used(self):
        """{profile id: when it was used the last time}: when its browser was closed, or opened if nobody saw it close."""
        with self._lock:
            return {name: max(e['opened'], e['closed']) for name, e in self._loaded()['used'].items()}

    # ------------------------------------------------------------------ profiles that are gone
    def forget(self, profile_ids):
        with self._lock:
            data = self._loaded()
            for name in profile_ids:
                for group in ('profiles', 'exits', 'used'):
                    data[group].pop(name, None)
            self._changed = True
        self.save()

    def keep_only(self, profile_ids):
        with self._lock:
            keep, data = set(profile_ids), self._loaded()
            gone = (set(data['profiles']) | set(data['exits']) | set(data['used'])) - keep
        if gone:
            self.forget(gone)


# ---------------------------------------------------------------------------------------------- in words
def _network(ip):
    """What a website takes for "the same address": an IPv4 address itself; for IPv6 the /64 network, inside which one connection uses many addresses."""
    try:
        address = ipaddress.ip_address(str(ip))
    except ValueError:
        return str(ip)
    return str(ipaddress.ip_network(f'{address}/64', strict=False)) if address.version == 6 else str(address)


def when(at):
    """'today at 14:03', 'on 24 Dec', 'on 24 Dec 2025'."""
    then, now = time.localtime(at), time.localtime()
    if then[:3] == now[:3]:
        return time.strftime('today at %H:%M', then)
    return 'on ' + str(then.tm_mday) + time.strftime(' %b' if then.tm_year == now.tm_year else ' %b %Y', then)


def where(place, with_address=True):
    """'Berlin, Germany (203.0.113.7)'"""
    name = ', '.join(x for x in (place.get('city'), place.get('country') or place.get('countryCode')) if x) or 'an unknown place'
    return f"{name} ({place['ip']})" if with_address else name


# Whose address it is, in the words of the lookup service.  Websites look it up in lists like that one.
NETWORKS = {'hosting': 'a hosting company', 'isp': 'an internet provider', 'business': 'a company', 'education': 'a school or university', 'government': 'a public authority'}


def whose(place):
    """'a hosting company (M247 Europe SRL)', or '' when the lookup service did not say."""
    kind = NETWORKS.get(place.get('networkKind'))
    return f"{kind} ({place['network']})" if kind and place.get('network') else kind or ''


def exit_change(before, now):
    """What is different from the last start: ('country' | 'network' | 'address' | '', a sentence for the person)."""
    if not before or not now or not now.get('ip') or _network(before.get('ip')) == _network(now['ip']):
        return '', ''                    # (the same address stays the same address, also when another lookup service places it in another country)
    new_proxy = before.get('proxy') != now.get('proxy')
    if before.get('countryCode') and now.get('countryCode') and before['countryCode'] != now['countryCode']:
        return 'country', (f"This profile now comes out in {where(now)}{', with its new proxy' if new_proxy else ''}. At its last start {when(before.get('at', 0))} it was "
                           f"{where(before)}. A website where it is logged in may ask for a security check.")
    if before.get('networkKind') == 'isp' and now.get('networkKind') == 'hosting':
        return 'network', (f"This profile now comes out at an address of {whose(now)}{', with its new proxy' if new_proxy else ''}. At its last start {when(before.get('at', 0))} it was one of "
                           f"{whose(before)}. Many websites are stricter with addresses of hosting companies.")
    if not new_proxy:
        return 'address', f"The proxy gave this profile another address in the same country: {now['ip']}. At its last start {when(before.get('at', 0))} it was {before['ip']}."
    return '', ''


def changes_all_the_time(before, kind):
    """A rotating proxy: the address (or even the country) was another one at the last start too.  Saying it at every start would only teach people not to look."""
    return bool(before) and {'country': before.get('jumps', 0) >= 2, 'network': before.get('turns', 0) >= 2}.get(kind, before.get('moves', 0) >= 1)


def shared_exit(ip, others):
    """The sentence about other profiles at the same address.  others: [(name, when it came out there, is it open now)], newest first."""
    named = [f'"{name}" ({"open now" if is_open else "last start " + when(at)})' for name, at, is_open in others[:3]]
    more = f' and {len(others) - 3} more' if len(others) > 3 else ''
    return f"It comes out at the same address ({ip}) as {', '.join(named)}{more}. A website can connect profiles that share an address."


def country_question(before, now):
    """Why a start waits for the person's yes (setting askCountryChange)."""
    return (f"It would come out in {where(now)}, and at its last start {when(before.get('at', 0))} it was {where(before, False)}. "
            "A website where it is logged in may ask for a security check. Start it anyway, or give it another proxy first.")
