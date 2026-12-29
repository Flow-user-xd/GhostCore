"""Turns a capture made with tools/capture.html on a real PC into a machine of GhostCore's list.

    python tools/capture_to_preset.py capture.json                                             only shows what it would be
    python tools/capture_to_preset.py capture.json --cpu "Core i7-13700H" --ram 32 --add       adds it (machines.py) and writes src/data/deviceCatalog.js anew

A browser knows neither the name of the CPU nor how much memory there is above 32 GB: both stand in the Task Manager (Ctrl+Shift+Esc, "Performance").
It also says whether GhostCore knows the graphics card, and what to add to gpu_strings.py and profile_rules.py when it does not.
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import gpu_strings  # noqa: E402
import machines  # noqa: E402
import profile_rules  # noqa: E402

FILE = os.path.join(ROOT, 'machines.py')


def panel_of(screen, kind):
    """The physical screen: Windows' scale makes the numbers a website reads smaller.  Rounding can leave them a pixel or two beside the real ones."""
    scale = screen.get('devicePixelRatio') or 1
    w, h = round((screen.get('width') or 0) * scale), round((screen.get('height') or 0) * scale)
    near = [(pw, ph) for pw, ph, _scales in profile_rules.PANELS.get(kind, ()) if abs(pw - w) <= 3 and abs(ph - h) <= 3]
    return near[0] if near else (w, h)


def new_id(cpu, gpu_key):
    text = re.sub(r'[^a-z0-9]+', '-', f'pc-{cpu}-{gpu_key}'.lower()).strip('-')[:56]
    taken = {p.id for p in profile_rules.PRESETS}
    return next(name for name in [text, *(f'{text}-{n}' for n in range(2, 100))] if name not in taken)


def write(rows, path):
    with open(FILE, encoding='utf-8') as f:
        head = f.read().split('ROWS = (')[0]
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(head + 'ROWS = (\n    # id, category, CPU, threads, memory in GB, graphics card (a key of profile_rules.GPUS), screen\n'
                + ''.join(f'    {tuple(row)!r},\n' for row in rows) + ')\n')


def show_strings(vendor, renderer, ua):
    print('--- the graphics card ---')
    print('reported vendor  :', vendor)
    print('reported renderer:', renderer)
    _v, _r, note = gpu_strings.normalize(vendor, renderer, ua)
    print('no rewrite needed' if not note else f'note: {note}')
    m = gpu_strings._WIN_REAL.match(renderer)
    if m:
        key, dev = (m.group('v'), m.group('name')), int(m.group('id'), 16)
        known = gpu_strings.PCI_IDS.get(key)
        if known is None:
            print(f"new graphics card - add to PCI_IDS in gpu_strings.py:\n    {key!r}: 0x{dev:04X},\nand a row to _GPU_ROWS in profile_rules.py (kind, threads and memory such machines have, Windows versions)")
        elif known == dev:
            print(f'PCI id 0x{dev:04X} matches gpu_strings.py' + (' (and it was marked unverified: you can remove it from UNVERIFIED)' if key in gpu_strings.UNVERIFIED else ''))
        else:
            print(f'DIFFERENT PCI id: this machine reports 0x{dev:04X}, gpu_strings.py has 0x{known:04X} (several boards share a name: keep the more common one)')


def main(argv=None, build=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('capture', help='the file from tools/capture.html')
    ap.add_argument('--cpu', '--name', default='', help='its name as the Task Manager shows it, without "Intel(R)" and "AMD"')
    ap.add_argument('--ram', type=int, choices=profile_rules.RAM_CHOICES, help='memory in GB; without it what Chrome says, which ends at 32')
    ap.add_argument('--add', action='store_true', help='put the machine into the list')
    args = ap.parse_args(argv)
    with open(args.capture, encoding='utf-8-sig') as f:
        cap = json.load(f)
    gl, ua = cap.get('webgl') or {}, cap.get('userAgent') or ''
    vendor, renderer = gl.get('unmaskedVendor') or '', gl.get('unmaskedRenderer') or ''
    if not renderer:
        raise SystemExit('The capture has no WebGL renderer (WebGL disabled in that browser?).')
    if 'Windows' not in ua:
        raise SystemExit('GhostCore only supports Windows presets: capture this on a Windows PC.')
    show_strings(vendor, renderer, ua)
    g = profile_rules.gpu_spec(vendor, renderer, ua)
    if g is None:
        raise SystemExit('This graphics card is not in the catalog yet, so the machine cannot be added before it is.')
    cpu = re.sub(r'\s+', ' ', re.sub(r'\((?:R|TM)\)|\b(?:Intel|AMD|CPU|Processor)\b', ' ', args.cpu, flags=re.I)).strip()
    row = (new_id(cpu or 'unnamed', g.key), profile_rules.CATEGORY_OF_KIND[g.kind], cpu, cap.get('hardwareConcurrency'), args.ram or int(cap.get('deviceMemory') or 8), g.key,
           panel_of(cap.get('screen') or {}, g.kind))
    print('\n--- the machine ---\n   ', row)
    why = 'Its CPU is missing: --cpu "Core i7-13700H".' if not cpu else profile_rules.machine_problem(row)
    twin = next((p for p in profile_rules.PRESETS if (p.cpu, p.threads, p.ram, p.gpu, tuple(p.panel)) == (row[2], row[3], row[4], row[5], tuple(row[6]))), None)
    if twin:
        why = f'It is in the list already: {twin.name}.'
    if why:
        print('Not added.' if args.add else 'It could not be added:', why)
        return 1 if args.add else 0
    if not args.add:
        print('Add it with --add.')
        return 0
    write([*machines.ROWS, row], FILE)
    print('Added to machines.py.')
    return (build or (lambda: subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'build_catalog.py')]).returncode))()


if __name__ == '__main__':
    sys.exit(main())
