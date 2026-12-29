"""Stand-ins for proxy passwords (and for the seller's link that gives a proxy a new address: it holds a key).

The dashboard runs in the person's everyday browser, beside its extensions, its developer tools and its cache.  It never has to know a proxy password: it only has to be able to say
"the one that is stored".  So the server gives it a stand-in for every password ("gckept:" and 32 letters), and puts the real one back when the stand-in returns with a request.

The same password always gets the same stand-in, also after GhostCore was started again: the dashboard can compare them, and a page that was open all the time goes on working.
Nobody can work out a password from its stand-in: it is an HMAC with a key that only the server has.
"""
import hashlib
import hmac

PREFIX = 'gckept:'
KEYS = ('password', 'rotateUrl')     # what is called this in a request or an answer is one


class Unknown(Exception):
    """A stand-in came back whose password is not stored any more."""


def _each(value, change):
    """A copy of `value` with every password in it changed."""
    if isinstance(value, dict):
        return {k: change(v) if k in KEYS and isinstance(v, str) and v else _each(v, change) for k, v in value.items()}
    return [_each(v, change) for v in value] if isinstance(value, list) else value


class StandIns:
    def __init__(self, secret, stored):
        """`secret`: bytes nobody else knows; the same ones at every start.  `stored()`: everything that is stored, for a stand-in from before a restart."""
        self._key = hmac.new(secret, b'ghostcore stand-ins 1', hashlib.sha256).digest()
        self._stored, self._known = stored, {}

    def of(self, password):
        if not password or password.startswith(PREFIX):
            return password
        name = PREFIX + hmac.new(self._key, password.encode('utf-8', 'surrogatepass'), hashlib.sha256).hexdigest()[:32]
        self._known[name] = password
        return name

    def _password_of(self, value):
        if not value.startswith(PREFIX):
            return value                                 # one that was just typed in
        if value not in self._known:
            self.hide(self._stored())
        if value not in self._known:
            raise Unknown(value)
        return self._known[value]

    def hide(self, data):
        """What the dashboard may see of `data`."""
        return _each(data, self.of)

    def open(self, data):
        """`data` with the real passwords in it again.  Raises Unknown."""
        return _each(data, self._password_of)
