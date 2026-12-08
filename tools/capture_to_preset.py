"""Turn a capture made with tools/capture.html on a real machine into (a) a ready-to-paste machine row for _PRESET_ROWS in
profile_rules.py (then run  python tools/build_catalog.py ) and (b) the PCI-id line for gpu_strings.py, and say whether the GPU
string is already in the catalog.

    python tools/capture_to_preset.py capture.json [--name "Core i7-13700H"] [--id game-i7-13700h-4060l] [--category "Gaming & creator laptops"]
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import gpu_strings  # noqa: E402
import profile_rules  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('capture')
    ap.add_argument('--name', default='Captured machine')
    ap.add_argument('--id', default='captured_machine')
    ap.add_argument('--category', default='Gaming & creator laptops')
    args = ap.parse_args()
    with open(args.capture, encoding='utf-8') as f:
        cap = json.load(f)
    gl = cap.get('webgl') or {}
    vendor, renderer = gl.get('unmaskedVendor') or '', gl.get('unmaskedRenderer') or ''
    if not renderer:
        raise SystemExit('The capture has no WebGL renderer (WebGL disabled in that browser?).')
    ua = cap.get('userAgent', '')
    if 'Windows' not in ua:
        raise SystemExit('GhostCore only supports Windows presets: capture this on a Windows PC.')
    scr = cap.get('screen', {})
    g = profile_rules.gpu_spec(vendor, renderer, ua)
    print('--- machine row (paste into _PRESET_ROWS in profile_rules.py, then run: python tools/build_catalog.py) ---')
    if g is None:
        print('# this GPU is not in the catalog yet: add a row to _GPU_ROWS (name, kind, allowed threads / RAM, Windows versions) first')
        gkey = 'NEW_GPU_KEY'
    else:
        gkey = g.key
    print("    (%r, %r, %r, %s, %s, %r, (%s, %s))," % (args.id, args.category, args.name, cap.get('hardwareConcurrency'),
          cap.get('deviceMemory') or 8, gkey, scr.get('width'), scr.get('height')))
    print('# captured screen is in CSS pixels at the capture PC\'s Windows scale (devicePixelRatio %s): the panel is the physical size' % cap.get('devicePixelRatio', '?'))
    print()
    print('--- GPU string check ---')
    print('reported vendor  :', vendor)
    print('reported renderer:', renderer)
    v2, r2, note = gpu_strings.normalize(vendor, renderer, ua)
    print('no rewrite needed' if not note else f'note: {note}')
    m = gpu_strings._WIN_REAL.match(renderer)
    if m:
        key = (m.group('v'), m.group('name'))
        dev = int(m.group('id'), 16)
        known = gpu_strings.PCI_IDS.get(key)
        if known is None:
            print(f"new GPU - add to PCI_IDS in gpu_strings.py:\n    {key!r}: 0x{dev:04X},")
        elif known == dev:
            print(f'PCI id 0x{dev:04X} matches gpu_strings.py' + (' (and it was marked unverified: you can remove it from UNVERIFIED)' if key in gpu_strings.UNVERIFIED else ''))
        else:
            print(f'DIFFERENT PCI id: this machine reports 0x{dev:04X}, gpu_strings.py has 0x{known:04X} (several boards share a name - '
                  'keep the more common one or tell me which machines you want covered)')


if __name__ == '__main__':
    main()
