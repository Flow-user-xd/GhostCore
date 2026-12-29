"""Which hardware a GhostCore profile may claim, and how to repair one that claims something impossible.

One source of truth for the dashboard (through the generated src/data/deviceCatalog.js), the server (every load / save / launch)
and the tests.  Nothing here reads a file or starts a process.

A website can read these things about a machine and compare them with each other and with what it knows:

    GPU (WebGL / WebGPU strings)   hardwareConcurrency (threads)   deviceMemory   screen size and scale   Windows version

so a profile is only believable when they come from ONE real machine.  The rules below encode that:

  * The GPU is always one of the strings a real Chrome produces (gpu_strings.PCI_IDS), and the vendor is DERIVED from it.
  * Threads and memory are values real machines have, and fit the class of the GPU (an RTX 4090 Laptop does not come with
    8 threads or 8 GB).
  * Threads never exceed this PC: a website can measure the real count with parallel workers.  Memory EQUALS this PC's: a site that
    asks for the Device-Memory client hint gets the header from the real RAM (nothing can change it without a second writer), so any
    other navigator.deviceMemory contradicts it.  A profile's RAM size is therefore the PC's own (its Chrome bucket).
  * The screen is a real panel, at the scale Windows really uses on this PC, and never smaller than the real screen (a
    maximised window would be bigger than the "screen" it claims).
  * The operating system is the PC's own (fonts, emoji and scrollbars are the real ones).
  * A profile only changes the NAME of the graphics card.  Its limits, its functions and every picture it draws come from the real one, and they are alike within one
    family (the same maker and generation).  Random profiles therefore keep to the family of this PC's own card (see "relatives" below; a switch on the Settings page).

Three tiers of choices (what the editor shows):
  1. normal      - a machine of that class that this PC can claim: selectable.
  2. rare        - selectable with a warning: a pairing real machines have but few do (an RTX 4090 with a 12-thread CPU or 16 GB).
  3. beyond this PC - more threads / another memory size / a smaller screen than this PC really has.  A website can catch these, so
                   they are only available when the profile has hardware.beyondPc = true (a switch in the editor, off by default),
                   and the editor lists exactly what a site could measure.  The system (Windows 10 / 11) stays this PC's in every case.

`host` is the dict host_info.get() returns (threads, deviceMemory, screen, dpr, os, ...) or None when nothing is known, in which
case the host-dependent rules are skipped.
"""
import re

import gpu_strings
import machines

THREAD_CHOICES = (4, 6, 8, 12, 14, 16, 18, 20, 22, 24, 28, 32)
RAM_CHOICES = (8, 16, 32, 64, 128)
OS_CHOICES = ('Windows 11', 'Windows 10')
MAX_DEVICE_MEMORY = 32          # Chrome 152+: desktop values are 2, 4, 8, 16, 32 (blink-dev "Update Device Memory API limits")
MIN_DEVICE_MEMORY = 2

# kind -> physical panels (width, height, Windows scale factors people really run them at)
PANELS = {
    'laptop-igpu': ((1920, 1080, (1.0, 1.25)), (1920, 1200, (1.0, 1.25, 1.5)), (2560, 1440, (1.25, 1.5)),
                    (2560, 1600, (1.25, 1.5)), (2880, 1800, (1.75, 2.0))),
    'laptop-dgpu': ((1920, 1080, (1.0, 1.25)), (1920, 1200, (1.0, 1.25)), (2560, 1440, (1.0, 1.25)), (2560, 1600, (1.0, 1.25, 1.5)),
                    (3840, 2400, (1.5, 2.0))),
    'desktop-dgpu': ((1920, 1080, (1.0,)), (1920, 1200, (1.0,)), (2560, 1080, (1.0,)), (2560, 1440, (1.0, 1.25)), (3440, 1440, (1.0,)),
                     (3840, 2160, (1.0, 1.25, 1.5, 1.75, 2.0))),
    'desktop-igpu': ((1366, 768, (1.0,)), (1920, 1080, (1.0,)), (1920, 1200, (1.0,)), (2560, 1440, (1.0,))),
}
# How often the randomizer gives a new profile each screen of its class: a pick weight (a normal screen 20, the preset's own screen 80,
# four times as likely).  Ultrawides are rare in real life: Valve's Steam Hardware Survey of August 2026 lists 2560x1080 at 0.67 % and
# 3440x1440 at 3.12 % of Windows primary displays (an audience of gamers, who own more ultrawides than other people), so they are
# weighted to come out at about 0.5 % and 2 % of random profiles on a typical PC (they were 8 % and 3.6 %).  Only the randomizer uses
# these weights: the editor still offers every screen of the class, and a profile made by hand can have any of them.
# Fix 20: 1920x1200 is a 16:10 panel, 2.97 % of Windows primary displays in Valve's Steam Hardware Survey of October 2026 (2.2 - 2.7 %
# in the months before; the survey is gamer-skewed, laptops with 16:10 screens are a little more common outside it).  Every class lists it
# and three laptop presets own it, so a random profile on a typical PC had it in 18.7 % of the draws; at weight 1 it comes out at about
# 4 % (the laptop presets that own it still draw it as their own screen).
PANEL_PICK_WEIGHT = 20
OWN_PANEL_PICK_WEIGHT = 80
RARE_PANEL_PICK_WEIGHT = {(1920, 1200): 1, (2560, 1080): 1, (3440, 1440): 9}
KIND_LABEL = {'laptop-igpu': 'Laptop, integrated graphics', 'laptop-dgpu': 'Laptop, graphics card',
              'desktop-dgpu': 'Desktop, graphics card', 'desktop-igpu': 'Desktop, integrated graphics'}

def _t(lo, hi=32):
    return tuple(t for t in THREAD_CHOICES if lo <= t <= hi)


# key, ANGLE vendor token, exact name in the renderer string, kind, allowed threads, allowed RAM (GB), Windows versions
_GPU_ROWS = (
    # NVIDIA desktop
    ('rtx4090',   'NVIDIA', 'NVIDIA GeForce RTX 4090',            'desktop-dgpu', _t(12), (16, 32, 64, 128), (10, 11)),
    ('rtx4080s',  'NVIDIA', 'NVIDIA GeForce RTX 4080 SUPER',      'desktop-dgpu', _t(12), (16, 32, 64, 128), (10, 11)),
    ('rtx4080',   'NVIDIA', 'NVIDIA GeForce RTX 4080',            'desktop-dgpu', _t(12), (16, 32, 64, 128), (10, 11)),
    ('rtx4070tis', 'NVIDIA', 'NVIDIA GeForce RTX 4070 Ti SUPER',  'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rtx4070ti', 'NVIDIA', 'NVIDIA GeForce RTX 4070 Ti',         'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rtx4070s',  'NVIDIA', 'NVIDIA GeForce RTX 4070 SUPER',      'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rtx4070',   'NVIDIA', 'NVIDIA GeForce RTX 4070',            'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rtx4060ti', 'NVIDIA', 'NVIDIA GeForce RTX 4060 Ti',         'desktop-dgpu', _t(12), (16, 32), (10, 11)),
    ('rtx4060',   'NVIDIA', 'NVIDIA GeForce RTX 4060',            'desktop-dgpu', _t(8), (8, 16, 32), (10, 11)),
    ('rtx3090',   'NVIDIA', 'NVIDIA GeForce RTX 3090',            'desktop-dgpu', _t(12), (16, 32, 64, 128), (10, 11)),
    ('rtx3080ti', 'NVIDIA', 'NVIDIA GeForce RTX 3080 Ti',         'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rtx3080',   'NVIDIA', 'NVIDIA GeForce RTX 3080',            'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rtx3070ti', 'NVIDIA', 'NVIDIA GeForce RTX 3070 Ti',         'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rtx3070',   'NVIDIA', 'NVIDIA GeForce RTX 3070',            'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rtx3060ti', 'NVIDIA', 'NVIDIA GeForce RTX 3060 Ti',         'desktop-dgpu', _t(12), (16, 32), (10, 11)),
    ('rtx3060',   'NVIDIA', 'NVIDIA GeForce RTX 3060',            'desktop-dgpu', _t(8), (8, 16, 32), (10, 11)),
    ('rtx3050',   'NVIDIA', 'NVIDIA GeForce RTX 3050',            'desktop-dgpu', _t(8), (8, 16, 32), (10, 11)),
    ('gtx1660s',  'NVIDIA', 'NVIDIA GeForce GTX 1660 SUPER',      'desktop-dgpu', _t(8), (8, 16, 32), (10, 11)),
    # NVIDIA laptop
    ('rtx4090l',  'NVIDIA', 'NVIDIA GeForce RTX 4090 Laptop GPU', 'laptop-dgpu', _t(24), (32, 64), (11,)),
    ('rtx4080l',  'NVIDIA', 'NVIDIA GeForce RTX 4080 Laptop GPU', 'laptop-dgpu', _t(20), (32, 64), (11,)),
    ('rtx4070l',  'NVIDIA', 'NVIDIA GeForce RTX 4070 Laptop GPU', 'laptop-dgpu', _t(16), (16, 32, 64), (11,)),
    ('rtx4060l',  'NVIDIA', 'NVIDIA GeForce RTX 4060 Laptop GPU', 'laptop-dgpu', _t(12), (16, 32), (11,)),
    ('rtx4050l',  'NVIDIA', 'NVIDIA GeForce RTX 4050 Laptop GPU', 'laptop-dgpu', _t(12), (16, 32), (11,)),
    ('rtx3050l',  'NVIDIA', 'NVIDIA GeForce RTX 3050 Laptop GPU', 'laptop-dgpu', _t(12), (8, 16, 32), (10, 11)),
    # Intel
    ('arc_a770',  'Intel', 'Intel(R) Arc(TM) A770 Graphics',      'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('arc_a750',  'Intel', 'Intel(R) Arc(TM) A750 Graphics',      'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('arc_mtl',   'Intel', 'Intel(R) Arc(TM) Graphics',           'laptop-igpu', (18, 22), (16, 32), (11,)),
    ('iris_xe',   'Intel', 'Intel(R) Iris(R) Xe Graphics',        'laptop-igpu', (8, 12, 16, 20), (8, 16, 32), (10, 11)),
    ('uhd770',    'Intel', 'Intel(R) UHD Graphics 770',           'desktop-igpu', _t(12), (8, 16, 32, 64), (10, 11)),
    ('uhd730',    'Intel', 'Intel(R) UHD Graphics 730',           'desktop-igpu', (8, 12, 16), (8, 16, 32), (10, 11)),
    ('uhd630',    'Intel', 'Intel(R) UHD Graphics 630',           'desktop-igpu', (8, 12, 16), (8, 16, 32), (10, 11)),
    # AMD
    ('rx7900xtx', 'AMD', 'AMD Radeon RX 7900 XTX',                'desktop-dgpu', _t(12), (16, 32, 64, 128), (10, 11)),
    ('rx7900xt',  'AMD', 'AMD Radeon RX 7900 XT',                 'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rx7800xt',  'AMD', 'AMD Radeon RX 7800 XT',                 'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rx7700xt',  'AMD', 'AMD Radeon RX 7700 XT',                 'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('rx7600xt',  'AMD', 'AMD Radeon RX 7600 XT',                 'desktop-dgpu', _t(12), (16, 32), (10, 11)),
    ('rx6800xt',  'AMD', 'AMD Radeon RX 6800 XT',                 'desktop-dgpu', _t(12), (16, 32, 64), (10, 11)),
    ('amd780m',   'AMD', 'AMD Radeon(TM) 780M Graphics',          'laptop-igpu', (16,), (16, 32), (11,)),
    ('amd680m',   'AMD', 'AMD Radeon(TM) Graphics',               'laptop-igpu', (12, 16), (8, 16, 32), (10, 11)),
)

# Added in fix 7: older (2016-2021) and budget cards and the integrated graphics of 2018-2021 laptops - machines millions of people still
# use on Windows 11 - so that a random profile is rarely the same machine as the PC it runs on, or as any other random profile.  Every
# id was checked against the PCI-ID listing (see gpu_strings.py).  Extra columns: PCI id when the name is shared by several chips
# (None = the one in gpu_strings.PCI_IDS), the largest screen (pixels) a card of that class is believably paired with (None = no limit),
# and the label the dashboard shows when the generic one would be ambiguous.
_P1440 = 2560 * 1440
_P3440 = 3440 * 1440
_P1600 = 2560 * 1600
_GPU_ROWS_FIX7 = (
    # NVIDIA desktop
    ('gtx1050ti', 'NVIDIA', 'NVIDIA GeForce GTX 1050 Ti',          'desktop-dgpu', _t(4, 12), (8, 16, 32), (10, 11), None, _P1440, None),
    ('gtx1060',   'NVIDIA', 'NVIDIA GeForce GTX 1060 6GB',         'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('gtx1650',   'NVIDIA', 'NVIDIA GeForce GTX 1650',             'desktop-dgpu', _t(4, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('gtx1650s',  'NVIDIA', 'NVIDIA GeForce GTX 1650 SUPER',       'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('gtx1660',   'NVIDIA', 'NVIDIA GeForce GTX 1660',             'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('gtx1660ti', 'NVIDIA', 'NVIDIA GeForce GTX 1660 Ti',          'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rtx2060',   'NVIDIA', 'NVIDIA GeForce RTX 2060',             'desktop-dgpu', _t(6, 20), (8, 16, 32), (10, 11), None, _P3440, None),
    ('rtx2060s',  'NVIDIA', 'NVIDIA GeForce RTX 2060 SUPER',       'desktop-dgpu', _t(8, 24), (16, 32, 64), (10, 11), None, _P3440, None),
    ('rtx2070',   'NVIDIA', 'NVIDIA GeForce RTX 2070',             'desktop-dgpu', _t(8, 24), (16, 32), (10, 11), None, _P3440, None),
    ('rtx2070s',  'NVIDIA', 'NVIDIA GeForce RTX 2070 SUPER',       'desktop-dgpu', _t(8, 24), (16, 32, 64), (10, 11), None, _P3440, None),
    # NVIDIA laptop
    ('rtx3050ti_l', 'NVIDIA', 'NVIDIA GeForce RTX 3050 Ti Laptop GPU', 'laptop-dgpu', _t(8, 20), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rtx3060_l', 'NVIDIA', 'NVIDIA GeForce RTX 3060 Laptop GPU',  'laptop-dgpu', _t(12, 20), (16, 32), (10, 11), None, _P1600, None),
    # Intel
    ('arc_a380',  'Intel', 'Intel(R) Arc(TM) A380 Graphics',       'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('arc_a580',  'Intel', 'Intel(R) Arc(TM) A580 Graphics',       'desktop-dgpu', _t(12, 24), (16, 32), (10, 11), None, _P1440, None),
    ('uhd620',    'Intel', 'Intel(R) UHD Graphics 620',            'laptop-igpu', (4, 8), (8, 16), (10, 11), None, None, None),
    ('iris_xe_tgl', 'Intel', 'Intel(R) Iris(R) Xe Graphics',       'laptop-igpu', (8,), (8, 16, 32), (10, 11), 0x9A49, None, 'Iris Xe (11th gen)'),
    ('uhd730_rkl', 'Intel', 'Intel(R) UHD Graphics 730',           'desktop-igpu', (12,), (8, 16, 32), (10, 11), 0x4C8B, None, 'UHD 730 (11th gen)'),
    ('uhd630_h',  'Intel', 'Intel(R) UHD Graphics 630',            'laptop-igpu', (8, 12), (8, 16, 32), (10, 11), 0x3E9B, None, 'UHD 630 (laptop)'),
    # AMD desktop
    ('rx570',     'AMD', 'Radeon RX 570 Series',                   'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rx580',     'AMD', 'Radeon RX 580 Series',                   'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rx5500xt',  'AMD', 'AMD Radeon RX 5500 XT',                  'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rx5700xt',  'AMD', 'AMD Radeon RX 5700 XT',                  'desktop-dgpu', _t(8, 24), (16, 32), (10, 11), None, _P3440, None),
    ('rx6500xt',  'AMD', 'AMD Radeon RX 6500 XT',                  'desktop-dgpu', _t(4, 12), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rx6600',    'AMD', 'AMD Radeon RX 6600',                     'desktop-dgpu', _t(6, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rx6600xt',  'AMD', 'AMD Radeon RX 6600 XT',                  'desktop-dgpu', _t(6, 16), (16, 32), (10, 11), None, _P1440, None),
    ('rx6650xt',  'AMD', 'AMD Radeon RX 6650 XT',                  'desktop-dgpu', _t(6, 16), (16, 32), (10, 11), None, _P1440, None),
    ('rx6700xt',  'AMD', 'AMD Radeon RX 6700 XT',                  'desktop-dgpu', _t(8, 24), (16, 32, 64), (10, 11), None, _P3440, None),
    ('rx7600',    'AMD', 'AMD Radeon RX 7600',                     'desktop-dgpu', _t(6, 16), (16, 32), (10, 11), None, _P1440, None),
    # AMD integrated (the same name as the Radeon 680M above: Chrome prints "AMD Radeon(TM) Graphics" for all of them)
    ('vega_renoir', 'AMD', 'AMD Radeon(TM) Graphics',              'laptop-igpu', (6, 8, 12, 16), (8, 16, 32), (10, 11), 0x1636, None, 'Radeon graphics (Vega, Ryzen 4000)'),
    ('vega_cezanne', 'AMD', 'AMD Radeon(TM) Graphics',             'laptop-igpu', (12, 16), (8, 16, 32), (10, 11), 0x1638, None, 'Radeon graphics (Vega, Ryzen 5000)'),
    # Added in wave 5: the rest of the RDNA 2 family (Radeon RX 6000 and the graphics inside Ryzen 6000 / 7000 processors)
    ('rx6400',    'AMD', 'AMD Radeon RX 6400',                     'desktop-dgpu', _t(4, 12), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rx6750xt',  'AMD', 'AMD Radeon RX 6750 XT',                  'desktop-dgpu', _t(12, 24), (16, 32, 64), (10, 11), None, _P3440, None),
    ('rx6800',    'AMD', 'AMD Radeon RX 6800',                     'desktop-dgpu', _t(12), (16, 32, 64), (10, 11), None, None, None),
    ('rx6900xt',  'AMD', 'AMD Radeon RX 6900 XT',                  'desktop-dgpu', _t(12), (16, 32, 64, 128), (10, 11), None, None, None),
    ('rx6950xt',  'AMD', 'AMD Radeon RX 6950 XT',                  'desktop-dgpu', _t(12), (16, 32, 64, 128), (10, 11), None, None, None),
    ('rx6500m',   'AMD', 'AMD Radeon RX 6500M',                    'laptop-dgpu', (12, 16), (8, 16, 32), (10, 11), None, _P1440, None),
    ('rx6600m',   'AMD', 'AMD Radeon RX 6600M',                    'laptop-dgpu', (12, 16), (16, 32), (10, 11), None, _P1440, None),
    ('rx6700m',   'AMD', 'AMD Radeon RX 6700M',                    'laptop-dgpu', (16,), (16, 32), (10, 11), None, _P1600, None),
    ('rx6800m',   'AMD', 'AMD Radeon RX 6800M',                    'laptop-dgpu', (16,), (16, 32), (10, 11), None, _P1600, None),
    ('radeon_raphael', 'AMD', 'AMD Radeon(TM) Graphics',           'desktop-igpu', (12, 16, 24, 32), (8, 16, 32, 64), (10, 11), 0x164E, None, 'Radeon graphics (Ryzen 7000 desktop)'),
)


# What such a machine usually comes with, where the table above also allows a less usual (but real) pairing: a high-end desktop card
# is mostly sold in a PC with 16+ threads and 32+ GB, yet 12 threads / 16 GB machines with one exist (a budget CPU, a GPU upgraded first).
# Those pairings are selectable with a warning (soft:threads-rare / soft:ram-rare).  key -> (usual minimum threads, usual minimum RAM)
_USUAL_MIN = {
    'rtx4090': (16, 32), 'rtx4080s': (16, 32), 'rtx4080': (16, 32), 'rtx3090': (16, 32), 'rtx3080ti': (16, 16),
    'rx7900xtx': (16, 32), 'rx7900xt': (16, 16), 'rx6900xt': (16, 16), 'rx6950xt': (16, 32),
}


class Gpu(dict):
    """A GPU a profile may claim: key, vendor ('Google Inc. (NVIDIA)'), renderer (the full ANGLE string), name, kind, threads,
    ram, windows, usual_threads / usual_ram (the smallest values such a machine usually has: below them the pairing is rare),
    family (maker and generation as Chrome names them in WebGPU, ('nvidia', 'lovelace')),
    tier (position in the table: higher = lower end, only used to find the nearest neighbour)."""
    __getattr__ = dict.get


def _build_gpus():
    out = []
    rows = [r + (None, None, None) for r in _GPU_ROWS] + list(_GPU_ROWS_FIX7)
    for i, (key, token, name, kind, threads, ram, windows, pci, max_pixels, short) in enumerate(rows):
        renderer = gpu_strings.windows_renderer(token, name, pci)
        if renderer is None:
            raise ValueError('no PCI id for %s / %s' % (token, name))
        pci = pci if pci is not None else gpu_strings.PCI_IDS[(token, name)]
        ut, ur = _USUAL_MIN.get(key, (min(threads), min(ram)))
        out.append(Gpu(key=key, token=token, vendor='Google Inc. (%s)' % token, renderer=renderer, name=name, kind=kind,
                       threads=tuple(threads), ram=tuple(ram), windows=tuple(windows), usual_threads=ut, usual_ram=ur, order=i,
                       pci=pci, max_pixels=max_pixels, label=short, family=gpu_strings.webgpu_adapter(renderer)))
    return out


GPUS = _build_gpus()
GPU_BY_KEY = {g.key: g for g in GPUS}
_GPU_BY_RENDERER = {g.renderer: g for g in GPUS}
_GPU_BY_NAME = {}
for _g in GPUS:                                       # a name shared by several chips (the old shapes carry no id) means the first row
    _GPU_BY_NAME.setdefault((_g.token, _g.name), _g)

# (id, category, cpu label, threads, RAM GB, gpu key, physical panel)
_PRESET_ROWS = (
    # --- laptops with integrated graphics
    ('ultra-i7-1260p-xe',      'Laptops & ultrabooks', 'Core i7-1260P',      16, 16, 'iris_xe',   (1920, 1200)),
    ('ultra-i5-12500h-xe',     'Laptops & ultrabooks', 'Core i5-12500H',     16, 16, 'iris_xe',   (1920, 1080)),
    ('ultra-i7-12700h-xe-16',  'Laptops & ultrabooks', 'Core i7-12700H',     20, 16, 'iris_xe',   (1920, 1080)),
    ('ultra-i7-12700h-xe-32',  'Laptops & ultrabooks', 'Core i7-12700H',     20, 32, 'iris_xe',   (1920, 1200)),
    ('ultra-cu5-125h',         'Laptops & ultrabooks', 'Core Ultra 5 125H',  18, 16, 'arc_mtl',   (1920, 1200)),
    ('ultra-cu7-155h-16',      'Laptops & ultrabooks', 'Core Ultra 7 155H',  22, 16, 'arc_mtl',   (1920, 1200)),
    ('ultra-cu7-155h-32',      'Laptops & ultrabooks', 'Core Ultra 7 155H',  22, 32, 'arc_mtl',   (2560, 1600)),
    ('ultra-cu9-185h',         'Laptops & ultrabooks', 'Core Ultra 9 185H',  22, 32, 'arc_mtl',   (2880, 1800)),
    ('ultra-r5-6600h',         'Laptops & ultrabooks', 'Ryzen 5 6600H',      12, 16, 'amd680m',   (1920, 1080)),
    ('ultra-r7-6800h',         'Laptops & ultrabooks', 'Ryzen 7 6800H',      16, 16, 'amd680m',   (1920, 1200)),
    ('ultra-r7-6800u',         'Laptops & ultrabooks', 'Ryzen 7 6800U',      16, 16, 'amd680m',   (1920, 1200)),
    ('ultra-r7-7840hs',        'Laptops & ultrabooks', 'Ryzen 7 7840HS',     16, 16, 'amd780m',   (1920, 1200)),
    ('ultra-r9-7940hs',        'Laptops & ultrabooks', 'Ryzen 9 7940HS',     16, 32, 'amd780m',   (2560, 1600)),
    ('ultra-r7-8840u',         'Laptops & ultrabooks', 'Ryzen 7 8840U',      16, 16, 'amd780m',   (1920, 1200)),
    ('ultra-i5-1235u-xe',      'Laptops & ultrabooks', 'Core i5-1235U',      12, 16, 'iris_xe',   (1920, 1080)),
    ('ultra-i7-1255u-xe',      'Laptops & ultrabooks', 'Core i7-1255U',      12, 16, 'iris_xe',   (1920, 1200)),
    ('ultra-i7-1355u-xe',      'Laptops & ultrabooks', 'Core i7-1355U',      12, 16, 'iris_xe',   (1920, 1200)),
    # --- gaming and creator laptops
    ('game-i5-12450h-3050l',   'Gaming & creator laptops', 'Core i5-12450H',  12, 16, 'rtx3050l', (1920, 1080)),
    ('game-i5-12450h-4050l',   'Gaming & creator laptops', 'Core i5-12450H',  12, 16, 'rtx4050l', (1920, 1080)),
    ('game-r5-5600h-3050l',    'Gaming & creator laptops', 'Ryzen 5 5600H',   12, 16, 'rtx3050l', (1920, 1080)),
    ('game-i5-12500h-3050l',   'Gaming & creator laptops', 'Core i5-12500H',  16, 16, 'rtx3050l', (1920, 1080)),
    ('game-i7-12700h-3050l',   'Gaming & creator laptops', 'Core i7-12700H',  20, 16, 'rtx3050l', (1920, 1080)),
    ('game-r5-7640hs-4050l',   'Gaming & creator laptops', 'Ryzen 5 7640HS',  12, 16, 'rtx4050l', (1920, 1080)),
    ('game-i5-13500h-4050l',   'Gaming & creator laptops', 'Core i5-13500H',  16, 16, 'rtx4050l', (1920, 1080)),
    ('game-i7-13620h-4060l',   'Gaming & creator laptops', 'Core i7-13620H',  16, 16, 'rtx4060l', (1920, 1080)),
    ('game-r7-7840hs-4060l',   'Gaming & creator laptops', 'Ryzen 7 7840HS',  16, 16, 'rtx4060l', (2560, 1600)),
    ('game-i7-13700h-4060l',   'Gaming & creator laptops', 'Core i7-13700H',  20, 32, 'rtx4060l', (2560, 1440)),
    ('game-i7-13700h-4070l',   'Gaming & creator laptops', 'Core i7-13700H',  20, 32, 'rtx4070l', (2560, 1600)),
    ('game-r9-7940hs-4070l',   'Gaming & creator laptops', 'Ryzen 9 7940HS',  16, 32, 'rtx4070l', (2560, 1600)),
    ('game-cu9-185h-4070l',    'Gaming & creator laptops', 'Core Ultra 9 185H', 22, 32, 'rtx4070l', (2560, 1600)),
    ('game-i9-13900h-4080l',   'Gaming & creator laptops', 'Core i9-13900H',  20, 32, 'rtx4080l', (2560, 1600)),
    ('game-i9-13900hx-4080l',  'Gaming & creator laptops', 'Core i9-13900HX', 32, 32, 'rtx4080l', (2560, 1600)),
    ('game-r9-7945hx-4080l',   'Gaming & creator laptops', 'Ryzen 9 7945HX',  32, 32, 'rtx4080l', (2560, 1600)),
    ('game-i9-14900hx-4080l',  'Gaming & creator laptops', 'Core i9-14900HX', 32, 64, 'rtx4080l', (2560, 1600)),
    ('game-i9-13980hx-4090l',  'Gaming & creator laptops', 'Core i9-13980HX', 32, 64, 'rtx4090l', (2560, 1600)),
    ('game-r9-7945hx-4090l',   'Gaming & creator laptops', 'Ryzen 9 7945HX',  32, 32, 'rtx4090l', (2560, 1600)),
    ('game-i9-14900hx-4090l',  'Gaming & creator laptops', 'Core i9-14900HX', 32, 64, 'rtx4090l', (3840, 2400)),
    # --- desktops and workstations
    ('desk-i3-12100-uhd730',   'Desktops & workstations', 'Core i3-12100',    8,  8,  'uhd730',   (1920, 1080)),
    ('desk-i5-12400-uhd730',   'Desktops & workstations', 'Core i5-12400',    12, 16, 'uhd730',   (1920, 1080)),
    ('desk-i5-13400-uhd730',   'Desktops & workstations', 'Core i5-13400',    16, 16, 'uhd730',   (1920, 1080)),
    ('desk-i5-12500-uhd770',   'Desktops & workstations', 'Core i5-12500',    12, 16, 'uhd770',   (1920, 1080)),
    ('desk-i7-12700-uhd770',   'Desktops & workstations', 'Core i7-12700',    20, 16, 'uhd770',   (1920, 1080)),
    ('desk-i7-13700-uhd770',   'Desktops & workstations', 'Core i7-13700',    24, 32, 'uhd770',   (2560, 1440)),
    ('desk-i3-12100f-1660s',   'Desktops & workstations', 'Core i3-12100F',   8,  8,  'gtx1660s', (1920, 1080)),
    ('desk-i5-12400-1660s',    'Desktops & workstations', 'Core i5-12400',    12, 16, 'gtx1660s', (1920, 1080)),
    ('desk-i5-12400-3060',     'Desktops & workstations', 'Core i5-12400',    12, 16, 'rtx3060',  (1920, 1080)),
    ('desk-r5-5600-3060',      'Desktops & workstations', 'Ryzen 5 5600',     12, 16, 'rtx3060',  (1920, 1080)),
    ('desk-r5-5600-3050',      'Desktops & workstations', 'Ryzen 5 5600',     12, 16, 'rtx3050',  (1920, 1080)),
    ('desk-r5-5600x-6800xt',   'Desktops & workstations', 'Ryzen 5 5600X',    12, 16, 'rx6800xt', (2560, 1440)),
    ('desk-r7-5800x-3070',     'Desktops & workstations', 'Ryzen 7 5800X',    16, 32, 'rtx3070',  (2560, 1440)),
    ('desk-r7-5800x3d-6800xt', 'Desktops & workstations', 'Ryzen 7 5800X3D',  16, 32, 'rx6800xt', (2560, 1440)),
    ('desk-i7-12700k-3070ti',  'Desktops & workstations', 'Core i7-12700K',   20, 32, 'rtx3070ti', (2560, 1440)),
    ('desk-r9-5900x-3080ti',   'Desktops & workstations', 'Ryzen 9 5900X',    24, 32, 'rtx3080ti', (2560, 1440)),
    ('desk-i9-12900k-3080',    'Desktops & workstations', 'Core i9-12900K',   24, 32, 'rtx3080',  (2560, 1440)),
    ('desk-i5-12400f-3060',    'Desktops & workstations', 'Core i5-12400F',   12, 16, 'rtx3060',  (1920, 1080)),
    ('desk-r5-5600x-3060ti',   'Desktops & workstations', 'Ryzen 5 5600X',    12, 16, 'rtx3060ti', (2560, 1440)),
    ('desk-r5-5600x-3070',     'Desktops & workstations', 'Ryzen 5 5600X',    12, 16, 'rtx3070',  (2560, 1440)),
    ('desk-i5-12400f-4060',    'Desktops & workstations', 'Core i5-12400F',   12, 16, 'rtx4060',  (1920, 1080)),
    ('desk-i5-13600k-4060',    'Desktops & workstations', 'Core i5-13600K',   20, 16, 'rtx4060',  (1920, 1080)),
    ('desk-r5-7600x-4060ti',   'Desktops & workstations', 'Ryzen 5 7600X',    12, 16, 'rtx4060ti', (2560, 1440)),
    ('desk-r5-7600x-7600xt',   'Desktops & workstations', 'Ryzen 5 7600X',    12, 16, 'rx7600xt', (1920, 1080)),
    ('desk-r7-7700x-7800xt',   'Desktops & workstations', 'Ryzen 7 7700X',    16, 32, 'rx7800xt', (2560, 1440)),
    ('desk-r7-7800x3d-4070tis', 'Desktops & workstations', 'Ryzen 7 7800X3D', 16, 32, 'rtx4070tis', (2560, 1440)),
    ('desk-i7-14700k-4070s',   'Desktops & workstations', 'Core i7-14700K',   28, 32, 'rtx4070s', (2560, 1440)),
    ('desk-r9-7900x-7900xtx',  'Desktops & workstations', 'Ryzen 9 7900X',    24, 32, 'rx7900xtx', (2560, 1440)),
    ('desk-i9-13900k-4080',    'Desktops & workstations', 'Core i9-13900K',   32, 32, 'rtx4080',  (2560, 1440)),
    ('desk-r9-7950x-4080s',    'Desktops & workstations', 'Ryzen 9 7950X',    32, 64, 'rtx4080s', (3840, 2160)),
    ('desk-i9-14900k-4090',    'Desktops & workstations', 'Core i9-14900K',   32, 64, 'rtx4090',  (3840, 2160)),
    ('desk-i7-13700k-a770',    'Desktops & workstations', 'Core i7-13700K',   24, 32, 'arc_a770', (2560, 1440)),
    ('desk-i5-13400f-a750',    'Desktops & workstations', 'Core i5-13400F',   16, 16, 'arc_a750', (1920, 1080)),
)

# Added in fix 7: real machines of 2018-2023 with 4-12 threads and 16 GB - the kind of PC most people have, and what this program can
# claim on a 12-thread / 16 GB PC.  Each row is a CPU + graphics + screen that was sold (or is commonly built); the thread counts are the
# CPUs' real ones (tests/test_hardware_pool.py checks them).  The laptops with a graphics card and an Intel CPU show the integrated
# graphics too (Chrome uses it by default on a laptop with switchable graphics), see the "ultra-*-uhd630" rows.
_L, _G, _D = 'Laptops & ultrabooks', 'Gaming & creator laptops', 'Desktops & workstations'
_PRESET_ROWS_FIX7 = (
    # --- laptops with integrated graphics
    ('ultra-i5-8250u-uhd620',  _L, 'Core i5-8250U',   8,  16, 'uhd620',      (1920, 1080)),
    ('ultra-i7-8550u-uhd620',  _L, 'Core i7-8550U',   8,  16, 'uhd620',      (1920, 1080)),
    ('ultra-i5-8300h-uhd630',  _L, 'Core i5-8300H',   8,  16, 'uhd630_h',    (1920, 1080)),
    ('ultra-i7-8750h-uhd630',  _L, 'Core i7-8750H',   12, 16, 'uhd630_h',    (1920, 1080)),
    ('ultra-i7-9750h-uhd630',  _L, 'Core i7-9750H',   12, 16, 'uhd630_h',    (1920, 1080)),
    ('ultra-i5-1135g7-xe',     _L, 'Core i5-1135G7',  8,  16, 'iris_xe_tgl', (1920, 1080)),
    ('ultra-i7-1165g7-xe',     _L, 'Core i7-1165G7',  8,  16, 'iris_xe_tgl', (1920, 1200)),
    ('ultra-r5-4500u-vega',    _L, 'Ryzen 5 4500U',   6,  16, 'vega_renoir', (1920, 1080)),
    ('ultra-r5-4600u-vega',    _L, 'Ryzen 5 4600U',   12, 16, 'vega_renoir', (1920, 1080)),
    ('ultra-r7-4700u-vega',    _L, 'Ryzen 7 4700U',   8,  16, 'vega_renoir', (1920, 1080)),
    ('ultra-r5-5600u-vega',    _L, 'Ryzen 5 5600U',   12, 16, 'vega_cezanne', (1920, 1080)),
    ('ultra-r5-5600h-vega',    _L, 'Ryzen 5 5600H',   12, 16, 'vega_cezanne', (1920, 1080)),
    # --- gaming and creator laptops
    ('game-i5-11400h-3050ti',  _G, 'Core i5-11400H',  12, 16, 'rtx3050ti_l', (1920, 1080)),
    ('game-i5-11400h-3060l',   _G, 'Core i5-11400H',  12, 16, 'rtx3060_l',   (1920, 1080)),
    ('game-r5-5600h-3050ti',   _G, 'Ryzen 5 5600H',   12, 16, 'rtx3050ti_l', (1920, 1080)),
    ('game-r5-5600h-3060l',    _G, 'Ryzen 5 5600H',   12, 16, 'rtx3060_l',   (1920, 1080)),
    ('game-i5-12450h-3060l',   _G, 'Core i5-12450H',  12, 16, 'rtx3060_l',   (1920, 1080)),
    # --- desktops
    ('desk-i3-8100-1050ti',    _D, 'Core i3-8100',    4,  16, 'gtx1050ti',   (1920, 1080)),
    ('desk-i5-8400-1060',      _D, 'Core i5-8400',    6,  16, 'gtx1060',     (1920, 1080)),
    ('desk-i7-8700-1060',      _D, 'Core i7-8700',    12, 16, 'gtx1060',     (1920, 1080)),
    ('desk-i3-9100f-1650',     _D, 'Core i3-9100F',   4,  16, 'gtx1650',     (1920, 1080)),
    ('desk-i5-9400f-1650',     _D, 'Core i5-9400F',   6,  16, 'gtx1650',     (1920, 1080)),
    ('desk-i5-9400f-1660',     _D, 'Core i5-9400F',   6,  16, 'gtx1660',     (1920, 1080)),
    ('desk-i7-9700-2060',      _D, 'Core i7-9700',    8,  16, 'rtx2060',     (1920, 1080)),
    ('desk-i3-10100f-1650',    _D, 'Core i3-10100F',  8,  16, 'gtx1650',     (1920, 1080)),
    ('desk-i5-10400f-1650s',   _D, 'Core i5-10400F',  12, 16, 'gtx1650s',    (1920, 1080)),
    ('desk-i5-10400f-1660s',   _D, 'Core i5-10400F',  12, 16, 'gtx1660s',    (1920, 1080)),
    ('desk-i5-10400f-2060',    _D, 'Core i5-10400F',  12, 16, 'rtx2060',     (1920, 1080)),
    ('desk-i5-11400f-3060',    _D, 'Core i5-11400F',  12, 16, 'rtx3060',     (1920, 1080)),
    ('desk-i5-11400f-2060s',   _D, 'Core i5-11400F',  12, 16, 'rtx2060s',    (2560, 1440)),
    ('desk-i5-11400-uhd730',   _D, 'Core i5-11400',   12, 16, 'uhd730_rkl',  (1920, 1080)),
    ('desk-r5-2600-580',       _D, 'Ryzen 5 2600',    12, 16, 'rx580',       (1920, 1080)),
    ('desk-r5-2600-570',       _D, 'Ryzen 5 2600',    12, 16, 'rx570',       (1920, 1080)),
    ('desk-r5-2600-1660ti',    _D, 'Ryzen 5 2600',    12, 16, 'gtx1660ti',   (1920, 1080)),
    ('desk-r5-3500-1650s',     _D, 'Ryzen 5 3500',    6,  16, 'gtx1650s',    (1920, 1080)),
    ('desk-r3-3100-1650',      _D, 'Ryzen 3 3100',    8,  16, 'gtx1650',     (1920, 1080)),
    ('desk-r5-3600-5700xt',    _D, 'Ryzen 5 3600',    12, 16, 'rx5700xt',    (2560, 1440)),
    ('desk-r5-3600-2060s',     _D, 'Ryzen 5 3600',    12, 16, 'rtx2060s',    (2560, 1440)),
    ('desk-r5-3600-5500xt',    _D, 'Ryzen 5 3600',    12, 16, 'rx5500xt',    (1920, 1080)),
    ('desk-r5-4500-6600',      _D, 'Ryzen 5 4500',    12, 16, 'rx6600',      (1920, 1080)),
    ('desk-r5-4500-6500xt',    _D, 'Ryzen 5 4500',    12, 16, 'rx6500xt',    (1920, 1080)),
    ('desk-r5-5500-6600',      _D, 'Ryzen 5 5500',    12, 16, 'rx6600',      (1920, 1080)),
    ('desk-r5-5500-3060',      _D, 'Ryzen 5 5500',    12, 16, 'rtx3060',     (1920, 1080)),
    ('desk-r5-5600-6600xt',    _D, 'Ryzen 5 5600',    12, 16, 'rx6600xt',    (1920, 1080)),
    ('desk-r5-5600-6650xt',    _D, 'Ryzen 5 5600',    12, 16, 'rx6650xt',    (2560, 1440)),
    ('desk-r5-5600-6700xt',    _D, 'Ryzen 5 5600',    12, 16, 'rx6700xt',    (2560, 1440)),
    ('desk-r5-5600x-2070s',    _D, 'Ryzen 5 5600X',   12, 16, 'rtx2070s',    (2560, 1440)),
    ('desk-i5-12400f-6600xt',  _D, 'Core i5-12400F',  12, 16, 'rx6600xt',    (1920, 1080)),
    ('desk-i5-12400f-a380',    _D, 'Core i5-12400F',  12, 16, 'arc_a380',    (1920, 1080)),
    ('desk-i5-12400f-a580',    _D, 'Core i5-12400F',  12, 16, 'arc_a580',    (2560, 1440)),
    ('desk-r5-7500f-4060',     _D, 'Ryzen 5 7500F',   12, 16, 'rtx4060',     (1920, 1080)),
    ('desk-r5-7600-4060',      _D, 'Ryzen 5 7600',    12, 16, 'rtx4060',     (1920, 1080)),
    ('desk-r5-7600-7600',      _D, 'Ryzen 5 7600',    12, 16, 'rx7600',      (1920, 1080)),
    # --- added in wave 5: more machines for families that had few of them, RDNA 2 first
    ('game-r5-5600h-6500m',    _G, 'Ryzen 5 5600H',   12, 16, 'rx6500m',     (1920, 1080)),
    ('game-r5-5600h-6600m',    _G, 'Ryzen 5 5600H',   12, 16, 'rx6600m',     (1920, 1080)),
    ('game-r7-5800h-6600m',    _G, 'Ryzen 7 5800H',   16, 16, 'rx6600m',     (1920, 1080)),
    ('game-r7-5800h-6700m',    _G, 'Ryzen 7 5800H',   16, 16, 'rx6700m',     (1920, 1080)),
    ('game-r9-5900hx-6800m',   _G, 'Ryzen 9 5900HX',  16, 16, 'rx6800m',     (2560, 1440)),
    ('ultra-r7-5800u-vega',    _L, 'Ryzen 7 5800U',   16, 16, 'vega_cezanne', (1920, 1080)),
    ('desk-i3-12100f-6400',    _D, 'Core i3-12100F',  8,  16, 'rx6400',      (1920, 1080)),
    ('desk-i5-10400-6400',     _D, 'Core i5-10400',   12, 16, 'rx6400',      (1920, 1080)),
    ('desk-i3-12100f-6500xt',  _D, 'Core i3-12100F',  8,  16, 'rx6500xt',    (1920, 1080)),
    ('desk-r5-5500-6500xt',    _D, 'Ryzen 5 5500',    12, 16, 'rx6500xt',    (1920, 1080)),
    ('desk-i5-9400f-6600',     _D, 'Core i5-9400F',   6,  16, 'rx6600',      (1920, 1080)),
    ('desk-i3-12100f-6600',    _D, 'Core i3-12100F',  8,  16, 'rx6600',      (1920, 1080)),
    ('desk-i5-10400f-6600',    _D, 'Core i5-10400F',  12, 16, 'rx6600',      (1920, 1080)),
    ('desk-i5-12400f-6600',    _D, 'Core i5-12400F',  12, 16, 'rx6600',      (1920, 1080)),
    ('desk-r5-3600-6600',      _D, 'Ryzen 5 3600',    12, 16, 'rx6600',      (1920, 1080)),
    ('desk-r5-5600-6600',      _D, 'Ryzen 5 5600',    12, 16, 'rx6600',      (1920, 1080)),
    ('desk-r5-3600-6600xt',    _D, 'Ryzen 5 3600',    12, 16, 'rx6600xt',    (1920, 1080)),
    ('desk-r5-5600x-6650xt',   _D, 'Ryzen 5 5600X',   12, 16, 'rx6650xt',    (2560, 1440)),
    ('desk-i5-12400f-6650xt',  _D, 'Core i5-12400F',  12, 16, 'rx6650xt',    (1920, 1080)),
    ('desk-r5-3600-6700xt',    _D, 'Ryzen 5 3600',    12, 16, 'rx6700xt',    (2560, 1440)),
    ('desk-r5-5600x-6700xt',   _D, 'Ryzen 5 5600X',   12, 16, 'rx6700xt',    (2560, 1440)),
    ('desk-i5-12400f-6700xt',  _D, 'Core i5-12400F',  12, 16, 'rx6700xt',    (2560, 1440)),
    ('desk-r5-5600x-6750xt',   _D, 'Ryzen 5 5600X',   12, 16, 'rx6750xt',    (2560, 1440)),
    ('desk-r5-7500f-6750xt',   _D, 'Ryzen 5 7500F',   12, 16, 'rx6750xt',    (2560, 1440)),
    ('desk-r5-5600x-6800',     _D, 'Ryzen 5 5600X',   12, 16, 'rx6800',      (2560, 1440)),
    ('desk-r5-7600-6800',      _D, 'Ryzen 5 7600',    12, 16, 'rx6800',      (2560, 1440)),
    ('desk-r7-5800x-6900xt',   _D, 'Ryzen 7 5800X',   16, 32, 'rx6900xt',    (2560, 1440)),
    ('desk-r9-5900x-6900xt',   _D, 'Ryzen 9 5900X',   24, 32, 'rx6900xt',    (3840, 2160)),
    ('desk-r7-5800x3d-6950xt', _D, 'Ryzen 7 5800X3D', 16, 32, 'rx6950xt',    (2560, 1440)),
    ('desk-r7-7700x-6950xt',   _D, 'Ryzen 7 7700X',   16, 32, 'rx6950xt',    (3840, 2160)),
    ('desk-r5-7600-radeon',    _D, 'Ryzen 5 7600',    12, 16, 'radeon_raphael', (1920, 1080)),
    ('desk-r5-7600x-radeon',   _D, 'Ryzen 5 7600X',   12, 16, 'radeon_raphael', (2560, 1440)),
    ('desk-r7-7700-radeon',    _D, 'Ryzen 7 7700',    16, 16, 'radeon_raphael', (1920, 1080)),
    ('desk-r9-7900-radeon',    _D, 'Ryzen 9 7900',    24, 32, 'radeon_raphael', (2560, 1440)),
    ('desk-i5-12400f-7600',    _D, 'Core i5-12400F',  12, 16, 'rx7600',      (1920, 1080)),
    ('desk-r5-7600-7700xt',    _D, 'Ryzen 5 7600',    12, 16, 'rx7700xt',    (2560, 1440)),
    ('desk-r5-7500f-7800xt',   _D, 'Ryzen 5 7500F',   12, 16, 'rx7800xt',    (2560, 1440)),
    ('desk-i5-9400f-580',      _D, 'Core i5-9400F',   6,  16, 'rx580',       (1920, 1080)),
    ('desk-r5-3600-580',       _D, 'Ryzen 5 3600',    12, 16, 'rx580',       (1920, 1080)),
    ('desk-i5-9400f-5500xt',   _D, 'Core i5-9400F',   6,  16, 'rx5500xt',    (1920, 1080)),
    ('desk-i5-10400f-5700xt',  _D, 'Core i5-10400F',  12, 16, 'rx5700xt',    (2560, 1440)),
    ('desk-r7-3700x-5700xt',   _D, 'Ryzen 7 3700X',   16, 16, 'rx5700xt',    (2560, 1440)),
    ('desk-i5-8400-1050ti',    _D, 'Core i5-8400',    6,  16, 'gtx1050ti',   (1920, 1080)),
    ('desk-r5-2600-1060',      _D, 'Ryzen 5 2600',    12, 16, 'gtx1060',     (1920, 1080)),
    ('desk-i3-12100f-a380',    _D, 'Core i3-12100F',  8,  16, 'arc_a380',    (1920, 1080)),
    ('desk-r5-5600-a750',      _D, 'Ryzen 5 5600',    12, 16, 'arc_a750',    (1920, 1080)),
)


class Preset(dict):
    __getattr__ = dict.get


def _gpu_short(g):
    if g.label:
        return g.label
    n = g.name
    for a, b in (('NVIDIA GeForce ', ''), ('Intel(R) ', ''), ('AMD ', ''), ('(R)', ''), ('(TM)', ''), (' Graphics', ''), (' Laptop GPU', ' Laptop')):
        n = n.replace(a, b)
    n = n.strip()
    return 'Radeon graphics (680M)' if g.key == 'amd680m' else n


def _machine_name(cpu, gpu, ram, panel):
    return '%s · %s · %d GB · %d×%d' % (cpu, _gpu_short(gpu), ram, panel[0], panel[1])


CATEGORY_OF_KIND = {'laptop-igpu': 'Laptops & ultrabooks', 'laptop-dgpu': 'Gaming & creator laptops', 'desktop-dgpu': 'Desktops & workstations', 'desktop-igpu': 'Desktops & workstations'}


def machine_problem(row):
    """Why a machine cannot stand in the list, or ''.  The same shape as the rows above."""
    pid, cat, cpu, thr, ram, gkey, panel = row
    g = GPU_BY_KEY.get(gkey)
    if g is None:
        return f'"{gkey}" is not a graphics card of the catalog.'
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{2,60}', str(pid)):
        return f'"{pid}" is not an id: small letters, digits and hyphens.'
    if cat != CATEGORY_OF_KIND[g.kind]:
        return f'A {g.name} belongs under "{CATEGORY_OF_KIND[g.kind]}".'
    if thr not in g.threads:
        return f'A CPU with {thr} threads does not come with a {g.name} (known: {", ".join(map(str, g.threads))}).'
    if ram not in g.ram:
        return f'{ram} GB of memory is not known with a {g.name} (known: {", ".join(map(str, g.ram))}).'
    if tuple(panel) not in [(w, h) for w, h, _scales in PANELS[g.kind]]:
        return f'A screen of {panel[0]} x {panel[1]} is not known with this kind of PC ({KIND_LABEL[g.kind]}).'
    return ''


def _build_presets():
    out = []
    for pid, cat, cpu, thr, ram, gkey, panel in _PRESET_ROWS + _PRESET_ROWS_FIX7 + machines.ROWS:
        out.append(Preset(id=pid, category=cat, cpu=cpu, threads=thr, ram=ram, gpu=gkey, panel=panel, name=_machine_name(cpu, GPU_BY_KEY[gkey], ram, panel)))
    return out


PRESETS = _build_presets()
PRESET_BY_ID = {p.id: p for p in PRESETS}
CATEGORIES = tuple(dict.fromkeys(p.category for p in PRESETS))


# --------------------------------------------------------------------------------------------------------------------
# host helpers
# --------------------------------------------------------------------------------------------------------------------
def device_memory(ram_gb):
    """What navigator.deviceMemory reports for a machine with `ram_gb` GB (Chrome 152+: a power of two from 2 to 32)."""
    try:
        r = float(ram_gb)
    except (TypeError, ValueError):
        return 8
    if r <= MIN_DEVICE_MEMORY:
        return MIN_DEVICE_MEMORY
    lo = 1
    while lo * 2 <= r:
        lo *= 2
    hi = lo * 2
    v = lo if (r - lo) <= (hi - r) else hi
    return max(MIN_DEVICE_MEMORY, min(MAX_DEVICE_MEMORY, v))


def _num(v, default=None):
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return default


def _scale_ok(scales, dpr):
    return dpr is None or any(abs(s - dpr) < 0.011 for s in scales)


def _css(w, h, dpr):
    d = dpr or 1.0
    return int(round(w / d)), int(round(h / d))      # python rounds .5 to even; profileRules.js does the same


def host_known(host):
    return bool(host) and host.get('source') in ('browser', 'system')


def host_threads(host):
    return _num(host.get('threads')) if host else None


def host_memory(host):
    return _num(host.get('deviceMemory')) if host else None


def limits_off(host):
    """`host` without the limits a profile is held to (threads, memory, screen); the scale, system and Windows build stay, they
    are not claims.  Used for a profile with hardware.beyondPc = true."""
    if not host:
        return host
    out = dict(host)
    out['threads'] = out['deviceMemory'] = out['screen'] = None
    return out


def effective_host(profile, host):
    """The host a profile is checked against: this PC, or (hardware.beyondPc is true) this PC without the limits."""
    hw = (profile or {}).get('hardware')
    return limits_off(host) if host and isinstance(hw, dict) and hw.get('beyondPc') is True else host


def host_differences(profile, host=None):
    """What a website could catch because the profile claims more (or other) than this PC has: [(code, text)].  Only a profile with the
    "beyond this PC" switch (hardware.beyondPc) reports such values; any other profile is held to this PC, so the list is empty, and
    it is empty for an unknown PC.  `host` is the real one, not limits_off()."""
    out = []
    if not host or (profile.get('hardware') or {}).get('beyondPc') is not True:
        return out
    hw, res = profile.get('hardware') or {}, profile.get('resolution') or {}
    ht, hm, hs, dpr = host_threads(host), host_memory(host), host.get('screen'), host.get('dpr')
    cores, ram = _num(hw.get('cpuCores')), _num(hw.get('memoryGb'))
    if ht is not None and cores is not None and cores > ht:
        out.append(('threads', 'claims %d threads, this PC has %d: a website can count the real threads with parallel workers' % (cores, ht)))
    if hm is not None and ram is not None and device_memory(ram) != hm:
        out.append(('memory', 'navigator.deviceMemory says %d GB, the Device-Memory request header (the real RAM) says %d GB: one header check shows it' % (device_memory(ram), hm)))
    w, h = _num(res.get('width')), _num(res.get('height'))
    if hs and w and h:
        cw, ch = _css(w, h, dpr)
        if cw < hs[0] or ch < hs[1]:
            out.append(('screen', 'screen %dx%d is smaller than this PC\'s: a maximised window would be bigger than it' % (cw, ch)))
    return out


def host_os(host):
    o = (host or {}).get('os')
    return o if o in OS_CHOICES else None


def host_windows_number(host):
    o = host_os(host)
    return int(o.split()[-1]) if o else None


# --------------------------------------------------------------------------------------------------------------------
# allowed values
# --------------------------------------------------------------------------------------------------------------------
def allowed_threads(gpu, host=None):
    cap = host_threads(host)
    return [t for t in gpu.threads if cap is None or t <= cap]


def allowed_ram(gpu, host=None):
    """RAM sizes of this GPU class whose Chrome deviceMemory bucket equals this PC's (the header comes from the real RAM)."""
    cap = host_memory(host)
    return [r for r in gpu.ram if cap is None or device_memory(r) == cap]


def allowed_panels(gpu, host=None):
    """Physical panels this GPU class comes with that a profile on `host` may claim, as dicts (w, h, scale, css).  A panel needs the
    Windows scale this PC really uses (a 2880x1800 panel does not exist at 100%); if this PC runs a scale no panel of the class has
    (110%, say) that condition is dropped.  A panel whose CSS size is smaller than this PC's screen is never allowed."""
    dpr = host.get('dpr') if host else None
    hs = host.get('screen') if host else None

    def collect(strict):
        out = []
        for w, h, scales in PANELS[gpu.kind]:
            if gpu.max_pixels and w * h > gpu.max_pixels:
                continue
            if strict and not _scale_ok(scales, dpr):
                continue
            cw, ch = _css(w, h, dpr)
            if hs and (cw < hs[0] or ch < hs[1]):
                continue
            out.append(dict(w=w, h=h, scale=dpr or 1.0, css=(cw, ch)))
        return out

    return collect(True) or collect(False)


def gpu_windows_ok(gpu, host=None):
    n = host_windows_number(host)
    return n is None or n in gpu.windows


def preset_fit_problems(preset, host=None):
    """Why `preset` cannot be claimed on `host` (empty list: it fits)."""
    g = GPU_BY_KEY[preset.gpu]
    out = []
    ht, hm = host_threads(host), host_memory(host)
    if ht is not None and preset.threads > ht:
        out.append('needs %d threads, this PC has %d' % (preset.threads, ht))
    if hm is not None and device_memory(preset.ram) != hm and not any(r >= g.usual_ram for r in allowed_ram(g, host)):       # (another usual memory size of this machine is as real)
        out.append('is not sold with the memory this PC has (%d GB)' % hm)
    if not gpu_windows_ok(g, host):
        out.append('is not sold with %s' % host_os(host))
    if not any(p['w'] == preset.panel[0] and p['h'] == preset.panel[1] for p in allowed_panels(g, host)):
        out.append('has a %dx%d screen that does not fit this PC\'s screen and scale' % preset.panel)
    return out


def fitting_presets(host=None):
    return [p for p in PRESETS if not preset_fit_problems(p, host)]


def preset_ram(preset, host=None):
    """The memory (GB) this machine has when it is claimed on `host`: its own, or the usual size this PC can claim."""
    g = GPU_BY_KEY[preset.gpu]
    fits = allowed_ram(g, host)
    return preset.ram if preset.ram in fits or not fits else _usual_first(fits, g.usual_ram)[0]


def preset_name(preset, host=None):
    """'Core i5-12400 · RTX 3060 · 16 GB · 1920×1080', with the memory it has on `host`."""
    return _machine_name(preset.cpu, GPU_BY_KEY[preset.gpu], preset_ram(preset, host), preset.panel)


def host_gpu(host=None):
    """The catalog GPU of this PC's own graphics card, from the real WebGL strings in the host snapshot; None when the snapshot has no
    GPU or the card is not in the catalog."""
    try:
        gl = ((host or {}).get('gpu') or {}).get('webgl') or {}
        return gpu_spec(gl.get('vendor'), gl.get('renderer')) if gl.get('renderer') else None
    except Exception:
        return None


def is_this_machine(preset, host=None):
    """True when claiming `preset` would describe this very PC: its own graphics card with its own thread count and memory.  A random
    profile never does (pick_preset): it would be the machine of the browser the user opens every day.  A profile made by hand may."""
    g = host_gpu(host)
    return bool(g) and preset.gpu == g.key and preset.threads == host_threads(host) and device_memory(preset_ram(preset, host)) == host_memory(host)


# --------------------------------------------------------------------------------------------------------------------
# relatives of this PC's own graphics card
# --------------------------------------------------------------------------------------------------------------------
# A profile gives the card another name and nothing else: limits, functions, the rounding of colours and every picture stay those of the real card.  Cards of one family (the
# same maker and generation, as Chrome itself names them in WebGPU) are alike in all of that; only their speed differs.  With another maker's name a website that knows the cards
# well can see that name and card do not belong together.
FAMILY_NAMES = {
    ('nvidia', 'kepler'): 'GeForce GTX 600 and 700', ('nvidia', 'maxwell'): 'GeForce GTX 900', ('nvidia', 'pascal'): 'GeForce GTX 10', ('nvidia', 'turing'): 'GeForce GTX 16 and RTX 20',
    ('nvidia', 'ampere'): 'GeForce RTX 30', ('nvidia', 'lovelace'): 'GeForce RTX 40', ('nvidia', 'blackwell'): 'GeForce RTX 50',
    ('amd', 'gcn-4'): 'Radeon RX 400 and 500', ('amd', 'gcn-5'): 'Radeon Vega', ('amd', 'rdna-1'): 'Radeon RX 5000', ('amd', 'rdna-2'): 'Radeon RX 6000 and 680M (RDNA 2)',
    ('amd', 'rdna-3'): 'Radeon RX 7000 and 780M (RDNA 3)', ('amd', 'rdna-4'): 'Radeon RX 9000 (RDNA 4)',
    ('intel', 'gen-9'): 'Intel UHD Graphics 600', ('intel', 'gen-11'): 'Intel Iris Plus (10th generation)', ('intel', 'gen-12-lp'): 'Intel Iris Xe and UHD Graphics 700',
    ('intel', 'gen-12-hp'): 'Intel Arc A', ('intel', 'xe-lpg'): 'Intel Arc graphics of Core Ultra', ('intel', 'xe-2-lpg'): 'Intel Arc graphics of Core Ultra 200V',
    ('intel', 'xe-2-hpg'): 'Intel Arc B',
}
MAKER_NAMES = {'nvidia': 'NVIDIA', 'amd': 'AMD', 'intel': 'Intel'}
MIN_RELATIVES = 3                # so many different machines (processor and card) a family must have for this PC; with fewer, all profiles would look alike


def host_family(host=None):
    """(maker, generation) of this PC's own card, ('amd', 'rdna-2'); the generation is '' when nobody knows it, both are when there is no card."""
    try:
        gpu = (host or {}).get('gpu') or {}
        maker, generation = gpu_strings.webgpu_adapter((gpu.get('webgl') or {}).get('renderer'))
        seen = [str((gpu.get('webgpu') or {}).get(k) or '').lower() for k in ('vendor', 'architecture')]          # a card that is newer than our table: what this PC's Chrome says
        return (seen[0], seen[1]) if not generation and seen[1] and seen[0] in ((maker,) if maker else MAKER_NAMES) else (maker, generation)
    except Exception:
        return '', ''


def family_name(family):
    """'Radeon RX 6000 and 680M (RDNA 2)', or 'AMD' when only the maker is known; '' when nothing is."""
    maker, generation = family
    return FAMILY_NAMES.get((maker, generation)) or (MAKER_NAMES.get(maker, '') + (' ' + generation if generation else '')).strip()


def kinship(gpu, host=None):
    """How close a card of the catalog is to this PC's own: 'same' (family: only the speed tells them apart), 'maker' (the same maker, another generation), 'other' (another
    maker), or '' when this PC's card is not known."""
    maker, generation = host_family(host)
    if not maker:
        return ''
    return 'other' if gpu.family[0] != maker else 'same' if generation and gpu.family[1] == generation else 'maker'


def related_presets(host=None, presets=None):
    """(machines, ring): the ones a random profile may be on this PC when it keeps to the family of the real card.  Ring 'same': all of them are of the family.  'maker': the
    family has too few machines for this PC, so the maker's other cards are in it too.  '': not even that helps, or the card is not known; then it is every machine that fits."""
    presets = fitting_presets(host) if presets is None else presets
    for ring, wanted in (('same', ('same',)), ('maker', ('same', 'maker'))):
        found = [p for p in presets if kinship(GPU_BY_KEY[p.gpu], host) in wanted and not is_this_machine(p, host)]
        if len({(p.cpu, p.gpu) for p in found}) >= MIN_RELATIVES:
            return found, ring
    return list(presets), ''


# --------------------------------------------------------------------------------------------------------------------
# lookups
# --------------------------------------------------------------------------------------------------------------------
_VENDOR_WORDS = (('NVIDIA', ('nvidia', 'geforce', 'rtx', 'gtx')), ('AMD', ('amd', 'radeon', 'ati')), ('Intel', ('intel', 'uhd', 'iris', 'arc')))


def vendor_token(*texts):
    blob = ' '.join(str(t or '') for t in texts).lower()
    for token, words in _VENDOR_WORDS:
        if any(w in blob for w in words):
            return token
    return ''


def gpu_spec(vendor, renderer, useragent=''):
    """The catalog GPU described by (vendor, renderer), after gpu_strings has repaired old string shapes; None when unknown."""
    g = _GPU_BY_RENDERER.get(str(renderer or ''))
    if g and g.vendor == vendor:
        return g
    v, r, _note = gpu_strings.normalize(vendor, renderer, useragent)
    g = _GPU_BY_RENDERER.get(r)
    if g:
        return g
    m = re.match(r'^ANGLE \((?P<v>[^,()]+), (?P<name>.+?)(?: \(0x[0-9A-Fa-f]{8}\))? Direct3D11', str(r or ''))
    if m:
        name = gpu_strings.NAME_ALIASES.get((m.group('v'), m.group('name')), m.group('name'))
        return _GPU_BY_NAME.get((m.group('v'), name))
    return None


def fallback_gpu(vendor, renderer, host=None):
    """A GPU for a profile whose GPU string is not one a real Chrome prints: the first fitting preset's GPU of the same maker."""
    token = vendor_token(vendor, renderer)
    fits = fitting_presets(host) or PRESETS
    for p in fits:
        if not token or GPU_BY_KEY[p.gpu].token == token:
            return GPU_BY_KEY[p.gpu]
    return GPU_BY_KEY[fits[0].gpu]


def _usual_first(values, floor):
    """`values` at or above `floor` (what such a machine usually has); all of them when none is.  Defaults and the randomizer use this, so
    only a person who picks it by hand gets a rare pairing."""
    values = list(values)
    return [v for v in values if v >= floor] or values


def _nearest(value, options):
    if not options:
        return value
    return min(options, key=lambda o: (abs(o - value), o))


# --------------------------------------------------------------------------------------------------------------------
# normalise / validate a profile
# --------------------------------------------------------------------------------------------------------------------
def normalize_profile(p, host=None):
    """Repair `p` (a profile dict) in place so it claims one believable machine.  Returns a list of plain-English notes, one per
    repair.  It only changes values that are invalid or that a website could catch (more threads / memory than this PC has, an
    operating system that is not this PC's, a screen smaller than this PC's); it never swaps a valid GPU for another one, so the
    identity of a profile that already has accounts does not move."""
    notes = []
    if not isinstance(p, dict):
        return notes
    hw = p.get('hardware')
    if not isinstance(hw, dict):
        hw = {}
        p['hardware'] = hw
    res = p.get('resolution')
    if not isinstance(res, dict):
        res = {}
        p['resolution'] = res
    if 'beyondPc' in hw:
        hw['beyondPc'] = hw.get('beyondPc') is True         # only a real true switches the limits off
    if hw.get('canvasNoise') != 'Real':                     # 'Real': this PC's own canvas and sound; anything else: the profile's own noise
        hw['canvasNoise'] = 'Noise'
    host = effective_host(p, host)

    # GPU: vendor is derived from the renderer
    vendor, renderer = hw.get('webGlVendor'), hw.get('webGlRenderer')
    g = gpu_spec(vendor, renderer, p.get('useragent', ''))
    if g is None:
        g = fallback_gpu(vendor, renderer, host)
        notes.append('GPU "%s" is not a string a real Chrome prints; now %s' % (str(renderer or '')[:60], g.name))
    elif (vendor, renderer) != (g.vendor, g.renderer):
        notes.append('GPU written the way Chrome prints it (%s)' % g.name)
    hw['webGlVendor'], hw['webGlRenderer'] = g.vendor, g.renderer

    # threads: a value real machines have, never more than this PC has
    cores = _num(hw.get('cpuCores'))
    old = cores
    if cores is None or cores < 1:
        cores = _usual_first(allowed_threads(g, host) or list(g.threads), g.usual_threads)[0]
    elif cores not in THREAD_CHOICES:
        cores = _nearest(cores, [t for t in THREAD_CHOICES])
    cap = host_threads(host)
    if cap is not None and cores > cap:
        cores = cap
    if cores != old:
        notes.append('CPU threads %s -> %d%s' % (old, cores, ' (this PC has %d)' % cap if cap is not None and cores == cap else ''))
    hw['cpuCores'] = cores

    # memory
    ram = _num(hw.get('memoryGb'))
    old = ram
    if ram is None or ram < 1:
        ram = _usual_first(allowed_ram(g, host) or list(g.ram), g.usual_ram)[0]
    elif ram not in RAM_CHOICES:
        ram = _nearest(ram, RAM_CHOICES)
    mcap = host_memory(host)
    if mcap is not None and device_memory(ram) != mcap:
        ram = mcap
    if ram != old:
        notes.append('memory %s GB -> %d GB%s' % (old, ram, ' (this PC reports %d GB, and the Device-Memory header would show it)' % mcap if mcap is not None and ram == mcap else ''))
    hw['memoryGb'] = ram

    # screen: a physical panel; never smaller (in CSS pixels) than this PC's screen
    w, h = _num(res.get('width')), _num(res.get('height'))
    if not w or not h or not (100 <= w <= 7680 and 100 <= h <= 4320):
        panels = allowed_panels(g, host) or [dict(w=1920, h=1080)]
        w, h = panels[0]['w'], panels[0]['h']
        notes.append('screen set to %dx%d' % (w, h))
    hs, dpr = (host or {}).get('screen'), (host or {}).get('dpr')
    if hs:
        cw, ch = _css(w, h, dpr)
        if cw < hs[0] or ch < hs[1]:
            nw, nh = int(round(hs[0] * (dpr or 1.0))), int(round(hs[1] * (dpr or 1.0)))
            notes.append('screen %dx%d is smaller than this PC\'s screen (a maximised window would be bigger than it), now %dx%d' % (w, h, nw, nh))
            w, h = nw, nh
    res['width'], res['height'], res['dpr'] = w, h, 1

    # operating system: this PC's
    cur = p.get('os') if p.get('os') in OS_CHOICES else None
    target = host_os(host) or cur or 'Windows 11'
    if p.get('os') != target:
        notes.append('system %s -> %s%s' % (p.get('os'), target, ' (this PC runs it; its fonts and scrollbars cannot be hidden)' if host_os(host) else ''))
    p['os'] = target
    return notes


def issues(p, host=None):
    """(code, text) for everything that makes the profile unbelievable.  Codes starting with 'soft:' are about how well the parts
    go together (they never change the identity of an existing profile); the others are errors normalize_profile() repairs."""
    out = []
    hw = p.get('hardware') or {}
    res = p.get('resolution') or {}
    real_host = host
    host = effective_host(p, host)
    g = gpu_spec(hw.get('webGlVendor'), hw.get('webGlRenderer'), p.get('useragent', ''))
    if g is None:
        return [('gpu', 'GPU string is not one a real Chrome prints')]
    if (hw.get('webGlVendor'), hw.get('webGlRenderer')) != (g.vendor, g.renderer):
        out.append(('gpu', 'GPU vendor / renderer are not written the way Chrome prints them'))
    cores, ram = _num(hw.get('cpuCores')), _num(hw.get('memoryGb'))
    if cores not in THREAD_CHOICES and not (host_threads(host) == cores):
        out.append(('threads', 'CPU threads %s is not a value real machines report' % cores))
    if ram not in RAM_CHOICES and not (host_memory(host) == ram):
        out.append(('ram', 'memory %s GB is not a value real machines have' % ram))
    if host_threads(host) is not None and cores is not None and cores > host_threads(host):
        out.append(('above-host-threads', 'claims %d threads, this PC has %d' % (cores, host_threads(host))))
    if host_memory(host) is not None and ram is not None and device_memory(ram) != host_memory(host):
        out.append(('host-memory', 'claims %d GB, this PC reports %d (the Device-Memory header would contradict it)' % (device_memory(ram), host_memory(host))))
    if host_os(host) and p.get('os') != host_os(host):
        out.append(('os', 'claims %s, this PC runs %s' % (p.get('os'), host_os(host))))
    if p.get('os') not in OS_CHOICES:
        out.append(('os', 'unknown system %s' % p.get('os')))
    hs, dpr = (host or {}).get('screen'), (host or {}).get('dpr')
    w, h = _num(res.get('width')), _num(res.get('height'))
    if not w or not h:
        out.append(('screen', 'no screen size'))
    elif hs:
        cw, ch = _css(w, h, dpr)
        if cw < hs[0] or ch < hs[1]:
            out.append(('screen-smaller-than-host', 'screen is smaller than this PC\'s'))
    # how well the parts go together
    if cores is not None and cores not in g.threads:
        if cores == host_threads(host):
            out.append(('soft:threads-capped', '%s usually comes with %d+ threads; this PC has %d, the most a profile can claim' % (g.name, min(g.threads), cores)))
        else:
            out.append(('soft:threads-class', '%d threads does not go with %s (%s)' % (cores, g.name, '/'.join(map(str, g.threads)))))
    if cores is not None and cores in g.threads and cores < g.usual_threads:
        out.append(('soft:threads-rare', '%d threads with %s is an uncommon pairing (it usually comes with %d+): possible, for example a budget CPU with a high-end card' % (cores, g.name, g.usual_threads)))
    if ram is not None and ram in g.ram and ram < g.usual_ram:
        out.append(('soft:ram-rare', '%d GB with %s is an uncommon pairing (it usually comes with %d GB or more): possible, for example a card upgraded first' % (ram, g.name, g.usual_ram)))
    if ram is not None and ram not in g.ram:
        if ram == host_memory(host):
            out.append(('soft:ram-capped', '%s usually comes with %d GB or more; this PC reports %d GB, the only size that matches the Device-Memory header' % (g.name, min(g.ram), ram)))
        else:
            out.append(('soft:ram-class', '%d GB does not go with %s' % (ram, g.name)))
    if p.get('os') in OS_CHOICES and int(p['os'].split()[-1]) not in g.windows:
        out.append(('soft:os-generation', '%s is not sold with %s' % (g.name, p['os'])))
    if w and h and not any(pw == w and ph == h for pw, ph, _s in PANELS[g.kind]):
        out.append(('soft:panel-class', '%dx%d is not a screen that comes with %s' % (w, h, KIND_LABEL[g.kind].lower())))
    if hw.get('beyondPc') is True:
        for code, text in host_differences(p, real_host):
            out.append(('soft:beyond-' + code, 'beyond this PC: ' + text))
    return out


def hard_issues(p, host=None):
    return [i for i in issues(p, host) if not i[0].startswith('soft:')]


# --------------------------------------------------------------------------------------------------------------------
# generation
# --------------------------------------------------------------------------------------------------------------------
def profile_from_preset(preset, host=None, ram=None, panel=None):
    """The hardware part of a new profile, claimed from `preset` (a Preset or its id).  `ram` / `panel` may pick another value the
    GPU class allows; anything not allowed is ignored."""
    if not isinstance(preset, dict):
        preset = PRESET_BY_ID[preset]
    g = GPU_BY_KEY[preset.gpu]
    ram_ok = allowed_ram(g, host)
    use_ram = ram if ram in ram_ok else preset_ram(preset, host)
    pan_ok = allowed_panels(g, host)
    use_panel = None
    for cand in ([panel] if panel else []) + [preset.panel]:
        if cand and any((p['w'], p['h']) == tuple(cand) for p in pan_ok):
            use_panel = tuple(cand)
            break
    if use_panel is None and pan_ok:
        use_panel = (pan_ok[0]['w'], pan_ok[0]['h'])
    if use_panel is None:
        use_panel = preset.panel
    out = {
        'os': host_os(host) or 'Windows 11',
        'resolution': {'width': use_panel[0], 'height': use_panel[1], 'dpr': 1},
        'hardware': {'cpuCores': preset.threads, 'memoryGb': use_ram, 'webGlVendor': g.vendor, 'webGlRenderer': g.renderer, 'canvasNoise': 'Noise'},
    }
    normalize_profile(out, host)        # a no-op for a preset that fits; caps a preset on a PC too small for any of them
    return out


def pick_preset(rng, host=None, category=None, strict=False):
    """A random preset that fits `host`; `rng` is anything with .random() / .choice() (random.Random, or a stub in tests).
    `strict`: only relatives of this PC's own graphics card (related_presets)."""
    fits = fitting_presets(host) or list(PRESETS)
    if strict:
        fits = related_presets(host, fits)[0]
    pool = [p for p in fits if not category or p.category == category] or fits
    others = [p for p in pool if not is_this_machine(p, host)]       # fix 20: never this PC's own CPU / GPU tuple (unless it is all there is)
    return rng.choice(others or pool)


def panel_pool(panels, own_panel):
    """The list random_hardware draws a screen from: each allowed panel repeated by its pick weight (see PANEL_PICK_WEIGHT).  The
    preset's own screen is four times as likely as a normal screen of its class, an ultrawide far less likely."""
    own = tuple(own_panel)
    pool = []
    for x in panels:
        wh = (x['w'], x['h'])
        pool.extend([x] * (OWN_PANEL_PICK_WEIGHT if wh == own else RARE_PANEL_PICK_WEIGHT.get(wh, PANEL_PICK_WEIGHT)))
    return pool


def random_hardware(rng, host=None, category=None, strict=False):
    """Hardware for a new random profile: a fitting preset, RAM and screen chosen among what its class allows (and this PC)."""
    pre = pick_preset(rng, host, category, strict)
    g = GPU_BY_KEY[pre.gpu]
    ram = rng.choice(_usual_first(allowed_ram(g, host) or [pre.ram], g.usual_ram))
    panels = allowed_panels(g, host) or [dict(w=pre.panel[0], h=pre.panel[1])]
    pan = rng.choice(panel_pool(panels, pre.panel))
    out = profile_from_preset(pre, host, ram=ram, panel=(pan['w'], pan['h']))
    out['presetId'] = pre.id
    out['presetName'] = '%s \u00b7 %s' % (pre.cpu, _gpu_short(g))     # no RAM / screen: those may differ from the preset's
    return out


def css_screen(profile, host=None):
    """(width, height) in CSS pixels the profile's screen has on this PC: the physical panel divided by the real scale."""
    res = profile.get('resolution') or {}
    w, h = _num(res.get('width'), 1920), _num(res.get('height'), 1080)
    dpr = (host or {}).get('dpr') or 1.0
    return _css(w, h, dpr)


def reported_threads(profile, host=None):
    """navigator.hardwareConcurrency the profile reports: what it claims, never more than the PC has (unless hardware.beyondPc)."""
    c = _num((profile.get('hardware') or {}).get('cpuCores'), 8)
    cap = host_threads(effective_host(profile, host))
    return min(c, cap) if cap is not None else c


def reported_device_memory(profile, host=None):
    """navigator.deviceMemory the profile reports (a Chrome 152+ desktop value): this PC's own when it is known (so JavaScript and
    the Sec-CH-Device-Memory header agree), else the bucket of the profile's RAM."""
    cap = host_memory(effective_host(profile, host))
    if cap is not None:
        return cap
    return device_memory(_num((profile.get('hardware') or {}).get('memoryGb'), 16))


# --------------------------------------------------------------------------------------------------------------------
# WebRTC mode of a profile (fix 14).  Stored as profile['proxy']['webrtc'] (the dashboard keeps it next to the proxy; it applies to a
# direct launch as well).  The browser itself decides what WebRTC does; the profile only picks the launch policy (a native setting,
# nothing is injected except for "Disabled").
#   Engine    the browser engine as it comes.  ungoogled-chromium (the portable engine) ships with "Disable Non-Proxied UDP" as its default,
#             so it gathers no ICE candidates at all and web calls cannot connect (documented in its default_settings.md)
#   Chrome    (dashboard label "Public IP only") a direct launch lets WebRTC work through this PC's PUBLIC address (STUN) and shows no local
#             address.  Fix 14 started it with the policy "default" ("like an ordinary Chrome"); measured on the Windows engine that policy puts this PC's
#             raw LAN address in the host candidate, where an ordinary Chrome shows an mDNS name, and no launch switch can change that: the engine is built
#             with enable_mdns=false (ungoogled-chromium flags.gn), the feature --enable-features=WebRtcHideLocalIpsWithMdns only acts in a build that
#             has mDNS (fix 15 tried it: no effect).  The policy default_public_interface_only (public address only, no host candidate) keeps the LAN
#             address private; the stored value stays "Chrome" so saved profiles keep working.
#   Disabled  the whole WebRTC API is removed: every RTC* / webkitRTC* global name in the page, its frames and its workers (fix 17; fix 16 only set
#             the two constructors to undefined, which left the names and the other constructors behind)
# A profile with a proxy always blocks UDP that skips the proxy: a real Chrome would leak this PC's own public address that way.
# The switch is --webrtc-ip-handling-policy (honoured by Chrome 158 and named in ungoogled-chromium's documentation); until fix 14 GhostCore
# passed --force-webrtc-ip-handling-policy, which Chrome 158 ignores (measured): the proxied profiles were protected by the engine's own default.
# "Proxy IP" is the old label of today's behaviour (it was a mode that never ran); it, and any unknown value, is "Engine".
# --------------------------------------------------------------------------------------------------------------------
WEBRTC_MODES = ('Engine', 'Chrome', 'Disabled')
WEBRTC_DEFAULT = 'Engine'


def webrtc_mode(value):
    """The mode a stored value means (an old or unknown value is the engine's own behaviour)."""
    return value if value in WEBRTC_MODES else WEBRTC_DEFAULT


def webrtc_policy(mode, has_proxy):
    """The value of --force-webrtc-ip-handling-policy for a launch, or '' when the engine is to keep its own setting."""
    mode = webrtc_mode(mode)
    if has_proxy or mode == 'Disabled':
        return 'disable_non_proxied_udp'        # nothing may go around the proxy; a disabled WebRTC must not leak through a frame the page hook missed
    if mode == 'Chrome':
        return 'default_public_interface_only'
    return ''


def webrtc_flag(mode, has_proxy):
    """The launch switch for a profile ('' = none: the engine keeps its own default)."""
    policy = webrtc_policy(mode, has_proxy)
    return '--webrtc-ip-handling-policy=' + policy if policy else ''


def webrtc_args(mode, has_proxy):
    """Every launch switch a profile's WebRTC mode needs, as a list ([] = nothing: the engine keeps its own behaviour).
    Fix 15 added --enable-features=WebRtcHideLocalIpsWithMdns here; fix 16 removed it again (measured on the Windows engine: no effect, mDNS is built out)."""
    flag = webrtc_flag(mode, has_proxy)
    return [flag] if flag else []


# --------------------------------------------------------------------------------------------------------------------
# Accept-Language (fix 22)
# --------------------------------------------------------------------------------------------------------------------
_LANG_TAG = re.compile(r'^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$')


def accept_language_header(languages):
    """The Accept-Language header Chrome builds from a language list: the first language without a weight, then q=0.9, 0.8 ... (never
    below 0.1).  ['de-DE', 'de', 'en-US', 'en'] -> 'de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7'.  `languages` is a list or a comma separated string."""
    if isinstance(languages, str):
        languages = languages.split(',')
    langs = [str(l).split(';')[0].strip() for l in languages if str(l).split(';')[0].strip()]
    out, q = [], 10
    for lang in langs:
        out.append(lang if q == 10 else '%s;q=0.%d' % (lang, q))
        if q > 1:
            q -= 1
    return ','.join(out)


def valid_language_list(languages):
    """True when every entry is a plain language tag (en-US, de, zh-Hans-CN ...), so it can be written into the browser's own language setting."""
    if isinstance(languages, str):
        languages = languages.split(',')
    langs = [str(l).strip() for l in languages]
    return bool(langs) and all(_LANG_TAG.match(l) for l in langs)


def catalog_for_js():
    """Everything the dashboard needs, as plain data (tools/build_catalog.py writes it into src/data/deviceCatalog.js)."""
    gpus = []
    for g in GPUS:
        gpus.append({'key': g.key, 'token': g.token, 'short': _gpu_short(g), 'vendor': g.vendor, 'renderer': g.renderer, 'name': g.name, 'kind': g.kind,
                     'pci': '0x%08X' % g.pci, 'maxPixels': g.max_pixels,
                     'threads': list(g.threads), 'ram': list(g.ram), 'windows': list(g.windows),
                     'usualThreads': g.usual_threads, 'usualRam': g.usual_ram, 'family': list(g.family)})
    presets = [{'id': p.id, 'category': p.category, 'cpu': p.cpu, 'threads': p.threads, 'ram': p.ram, 'gpu': p.gpu,
                'panel': list(p.panel), 'name': p.name} for p in PRESETS]
    panels = {k: [[w, h, list(s)] for w, h, s in v] for k, v in PANELS.items()}
    pick = {'normal': PANEL_PICK_WEIGHT, 'own': OWN_PANEL_PICK_WEIGHT, 'rare': [[w, h, n] for (w, h), n in sorted(RARE_PANEL_PICK_WEIGHT.items())]}
    return {'gpus': gpus, 'presets': presets, 'panels': panels, 'panelPick': pick, 'kindLabel': KIND_LABEL, 'categories': list(CATEGORIES),
            'threadChoices': list(THREAD_CHOICES), 'ramChoices': list(RAM_CHOICES), 'osChoices': list(OS_CHOICES),
            'maxDeviceMemory': MAX_DEVICE_MEMORY, 'minDeviceMemory': MIN_DEVICE_MEMORY, 'minRelatives': MIN_RELATIVES,
            'familyNames': [[maker, generation, name] for (maker, generation), name in FAMILY_NAMES.items()], 'makerNames': MAKER_NAMES,
            'nameAliases': [[v, a, b] for (v, a), b in gpu_strings.NAME_ALIASES.items()]}
