"""Are the packages GhostCore needs installed, in a version that fits?  Exit code 0 = yes, 1 = no.  start.bat runs pip only when it says no: pip on every
start takes seconds and needs the internet.  What fits stands in requirements.txt behind "accepted:"; what pip then installs is one exact version."""
import os
import re
import sys
from importlib import metadata

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'requirements.txt')


def number(version):
    """'17.4' -> (17, 4); what follows the numbers (rc1, .post2) does not matter here."""
    return tuple(int(n) for n in re.match(r'\d+(?:\.\d+)*', version).group(0).split('.'))


def fits(have, rules):
    """'17.4' and '>=12,<18' -> True"""
    have = number(have)
    for op, want in re.findall(r'(>=|<=|==|!=|<|>)\s*([\d.]+)', rules):
        want = number(want)
        size = max(len(have), len(want))
        a, b = (v + (0,) * (size - len(v)) for v in (have, want))
        if not {'>=': a >= b, '<=': a <= b, '==': a == b, '!=': a != b, '<': a < b, '>': a > b}[op]:
            return False
    return True


def accepted(text):
    """[(package, rules)] from the lines '# accepted: package rules'."""
    return re.findall(r'^#\s*accepted:\s*([A-Za-z0-9._-]+)\s*(.*?)\s*$', text, re.M)


def problems(text, installed=metadata.version):
    out = [] if accepted(text) else ['requirements.txt does not say what is accepted']
    for name, rules in accepted(text):
        try:
            have = installed(name)
        except metadata.PackageNotFoundError:
            out.append(f'{name} is missing')
            continue
        if fits(have, rules):
            print(f'  {name} {have}')
        else:
            out.append(f'{name} {have} does not fit {rules}')
    return out


if __name__ == '__main__':
    with open(FILE, encoding='utf-8') as f:
        found = problems(f.read())
    for p in found:
        print('  ' + p)
    sys.exit(1 if found else 0)
