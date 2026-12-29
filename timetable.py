"""Opening and closing profiles by the clock, for as long as GhostCore runs.

  timetable.json    [{'id', 'name', 'profiles': [ids], 'group': a name or '', 'days': [0 Monday ... 6 Sunday], 'start': 'HH:MM', 'stop': 'HH:MM' or '', 'spread': minutes, 'on': true,
                      'ran': the day of its last turn, 'opened': [ids it has opened and not closed again]}]

A turn that was missed because the PC was off or asleep is made up for as long as its time lasts; one without an end only within a quarter of an hour.  At the end only those browsers are closed
that the timetable has opened itself.  Nothing is answered on behalf of the person: a profile that waits for a yes (another country, the kill switch) goes on waiting.
"""
import datetime
import hashlib
import re
import secrets
import threading

import store

MOST, LATE_MINUTES, MOST_SPREAD = 50, 15, 120
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')


class TimetableError(Exception):
    """The text is a sentence for the person."""


def _clock(text):
    m = re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)', str(text or '').strip())
    return datetime.time(int(m.group(1)), int(m.group(2))) if m else None


def clean(entry, valid_id):
    """An entry in the form it is stored in.  Raises TimetableError."""
    start, stop = _clock(entry.get('start')), _clock(entry.get('stop'))
    if start is None:
        raise TimetableError('Type a time for the start, for example 09:00.')
    if entry.get('stop') and stop is None:
        raise TimetableError('Type a time for the end, for example 17:30, or leave it empty.')
    if stop == start:
        raise TimetableError('Start and end are the same time.')
    days = sorted({d for d in entry.get('days') or [] if type(d) is int and 0 <= d <= 6}) if isinstance(entry.get('days'), list) else []
    if not days:
        raise TimetableError('Choose at least one day.')
    group = ' '.join(str(entry.get('group') or '').split())[:60]
    profiles = [p for p in dict.fromkeys(entry.get('profiles') or []) if valid_id(p)] if isinstance(entry.get('profiles'), list) else []
    if not group and not profiles:
        raise TimetableError('Choose at least one profile, or a group.')
    try:
        spread = min(MOST_SPREAD, max(0, int(entry.get('spread') or 0)))
    except (TypeError, ValueError):
        spread = 0
    return {'id': entry['id'] if valid_id(entry.get('id')) else 'time-' + secrets.token_hex(6), 'name': ' '.join(str(entry.get('name') or '').split())[:60], 'profiles': [] if group else profiles, 'group': group, 'days': days,
            'start': start.strftime('%H:%M'), 'stop': stop.strftime('%H:%M') if stop else '', 'spread': spread, 'on': entry.get('on') is not False}


def turn(entry, day):
    """(begin, end or None) of this entry on `day` (a date): with a few minutes more, another number each day but always the same one for that day."""
    later = int(hashlib.sha256(f"{entry['id']} {day.isoformat()}".encode()).hexdigest()[:8], 16) % (entry['spread'] * 60 + 1) if entry['spread'] else 0
    begin = datetime.datetime.combine(day, _clock(entry['start'])) + datetime.timedelta(seconds=later)
    if not entry['stop']:
        return begin, None
    end = datetime.datetime.combine(day, _clock(entry['stop'])) + datetime.timedelta(seconds=later)
    return begin, end if _clock(entry['stop']) > _clock(entry['start']) else end + datetime.timedelta(days=1)          # past midnight


def current(entry, now):
    """The day whose turn is on right now, or None."""
    for back in (0, 1):
        day = now.date() - datetime.timedelta(days=back)
        if day.weekday() in entry['days']:
            begin, end = turn(entry, day)
            if begin <= now < (end or begin + datetime.timedelta(minutes=LATE_MINUTES)):
                return day
    return None


def next_start(entry, now):
    """When it opens something the next time (a datetime), or None."""
    if entry['on']:
        for ahead in range(0, 9):
            day = now.date() + datetime.timedelta(days=ahead)
            if day.weekday() in entry['days'] and day.isoformat() != entry.get('ran') and turn(entry, day)[0] > now:
                return turn(entry, day)[0]
    return None


class Timetable:
    def __init__(self, path, valid_id, logger=None):
        self._store, self._valid, self._logger = store.get_store(path, logger), valid_id, logger
        self._guard = threading.RLock()

    def _known(self):
        out, stored = [], self._store.read(default=[])
        for e in stored if isinstance(stored, list) else []:
            try:
                out.append({**clean(e, self._valid), 'ran': str(e.get('ran') or ''), 'opened': [p for p in e.get('opened') or [] if self._valid(p)]})
            except (TimetableError, AttributeError, TypeError):
                continue
        return out

    def all(self, now=None):
        now = now or datetime.datetime.now()
        return [{**{k: e[k] for k in ('id', 'name', 'profiles', 'group', 'days', 'start', 'stop', 'spread', 'on')}, 'next': int(when.timestamp()) if (when := next_start(e, now)) else None} for e in self._known()]

    def save(self, entry, now=None):
        """A new one, or the new version of the one with this id.  A turn that is on right now is not made up for: whoever types "09:00" at ten means tomorrow."""
        now = now or datetime.datetime.now()
        with self._guard:
            new, known = clean(entry, self._valid), self._known()
            old = next((e for e in known if e['id'] == new['id']), None)
            if old is None and len(known) >= MOST:
                raise TimetableError(f'{MOST} entries are the most GhostCore keeps. Delete one first.')
            day = current(new, now)
            new.update(ran=day.isoformat() if day else (old or {}).get('ran', ''), opened=(old or {}).get('opened', []))
            self._store.write([new if e['id'] == new['id'] else e for e in known] + ([] if old else [new]), backups=False)
            return new['id']

    def remove(self, entry_id):
        with self._guard:
            self._store.write([e for e in self._known() if e['id'] != entry_id], backups=False)

    def forget_profiles(self, gone):
        """These profiles are erased for good."""
        with self._guard:
            known = self._known()
            if any(set(e['profiles']) & set(gone) for e in known):
                left = [dict(e, profiles=[p for p in e['profiles'] if p not in gone]) for e in known]
                self._store.write([e for e in left if e['group'] or e['profiles']], backups=False)

    def look(self, profiles, is_open, start, stop, now=None):
        """Do what the clock says.  `profiles()`: [(id, group)], `is_open(id)`, `start(id, entry)` -> True when it was opened or is being opened, `stop(id)`.  Called every few seconds."""
        now = now or datetime.datetime.now()
        with self._guard:
            known = self._known()
            if not any(e['on'] or e['opened'] for e in known):
                return
            wants = lambda e: [pid for pid, group in profiles() if (group.casefold() == e['group'].casefold() if e['group'] else pid in e['profiles'])]
            days = {e['id']: current(e, now) if e['on'] else None for e in known}
            changed, to_stop, to_start = False, [], []
            for e in known:
                day = days[e['id']]
                if e['opened'] and (not e['stop'] or day is None or day.isoformat() != e['ran']):       # its time is over; or somebody switched it off meanwhile, and the browsers are theirs now
                    keep = [pid for pid in e['opened'] if day and e['stop'] and is_open(pid) and pid in wants(e)]                 # (open since the last turn, and wanted in this one too)
                    for pid in [p for p in e['opened'] if p not in keep] if e['on'] and e['stop'] else []:
                        other = next((o for o in known if o is not e and days[o['id']] and o['stop'] and pid in wants(o)), None)
                        if other is None:
                            to_stop.append(pid)
                        elif pid not in other['opened']:                                               # another entry wants it open for longer: that one closes it
                            other['opened'].append(pid)
                    e['opened'], changed = keep, True
                if day and day.isoformat() != e['ran']:
                    e['ran'], changed = day.isoformat(), True
                    to_start.append((e, wants(e)))
            if changed:
                self._store.write(known, backups=False)                                                # (first: a crash in the middle must not open everything again and again)
        for pid in dict.fromkeys(to_stop):
            if is_open(pid):
                stop(pid)
        for e, wanted in to_start:
            for pid in wanted:
                if not is_open(pid) and start(pid, e) and e['stop']:
                    with self._guard:                                                                  # (after each one: GhostCore may be ended while it is still opening the others)
                        self._store.write([dict(k, opened=k['opened'] + [pid]) if k['id'] == e['id'] and pid not in k['opened'] else k for k in self._known()], backups=False)
