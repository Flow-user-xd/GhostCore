"""Are the packages in requirements.txt installed, in a version that fits?  Exit code 0 = yes, 1 = no.  start.bat runs pip only when it says no: pip on every
start takes seconds and needs the internet."""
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


def problems(text, installed=metadata.version):
    out = []
    for line in text.splitlines():
        line = line.split('#')[0].strip()
        if not line:
            continue
        name, rules = re.match(r'([A-Za-z0-9._-]+)\s*(.*)', line).groups()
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
