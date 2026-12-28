"""WebGL vendor / renderer strings in the exact shape a real Chrome produces.

A real Chrome on Windows (ANGLE / Direct3D 11) reports, for example
    vendor   Google Inc. (NVIDIA)
    renderer ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)
The older presets lacked the "(0x........)" PCI device id and the trailing ", D3D11", which no current Chrome omits.
GhostCore is Windows-only, so only this Windows (ANGLE / Direct3D 11) form is produced: macOS (Metal) and Linux (OpenGL)
strings were removed together with those operating systems.

normalize() turns the old shapes into the real ones and leaves already-correct strings alone, so it is safe to call on
every launch and every save.  The PCI ids below come from the public PCI-ID listings (not from captures on your own
machine): spot-check any you rely on with tools/capture.html on a real computer, and add what you learn to PCI_IDS.
"""
import re

# (ANGLE vendor token, exact name as it appears in the renderer string) -> PCI device id
PCI_IDS = {
    # NVIDIA desktop
    ('NVIDIA', 'NVIDIA GeForce RTX 4090'): 0x2684,
    ('NVIDIA', 'NVIDIA GeForce RTX 4080 SUPER'): 0x2702,
    ('NVIDIA', 'NVIDIA GeForce RTX 4080'): 0x2704,
    ('NVIDIA', 'NVIDIA GeForce RTX 4070 Ti SUPER'): 0x2705,
    ('NVIDIA', 'NVIDIA GeForce RTX 4070 Ti'): 0x2782,
    ('NVIDIA', 'NVIDIA GeForce RTX 4070 SUPER'): 0x2783,
    ('NVIDIA', 'NVIDIA GeForce RTX 4070'): 0x2786,
    ('NVIDIA', 'NVIDIA GeForce RTX 4060 Ti'): 0x2803,
    ('NVIDIA', 'NVIDIA GeForce RTX 4060'): 0x2882,
    ('NVIDIA', 'NVIDIA GeForce RTX 3090'): 0x2204,
    ('NVIDIA', 'NVIDIA GeForce RTX 3080 Ti'): 0x2208,
    ('NVIDIA', 'NVIDIA GeForce RTX 3080'): 0x2206,
    ('NVIDIA', 'NVIDIA GeForce RTX 3070 Ti'): 0x2482,
    ('NVIDIA', 'NVIDIA GeForce RTX 3070'): 0x2484,
    ('NVIDIA', 'NVIDIA GeForce RTX 3060 Ti'): 0x2486,
    ('NVIDIA', 'NVIDIA GeForce RTX 3060'): 0x2503,
    ('NVIDIA', 'NVIDIA GeForce RTX 3050'): 0x2507,
    ('NVIDIA', 'NVIDIA GeForce GTX 1660 SUPER'): 0x21C4,
    # NVIDIA laptop
    ('NVIDIA', 'NVIDIA GeForce RTX 4090 Laptop GPU'): 0x2757,
    ('NVIDIA', 'NVIDIA GeForce RTX 4080 Laptop GPU'): 0x27E0,
    ('NVIDIA', 'NVIDIA GeForce RTX 4070 Laptop GPU'): 0x2860,
    ('NVIDIA', 'NVIDIA GeForce RTX 4060 Laptop GPU'): 0x28E0,
    ('NVIDIA', 'NVIDIA GeForce RTX 4050 Laptop GPU'): 0x28A1,
    ('NVIDIA', 'NVIDIA GeForce RTX 3050 Laptop GPU'): 0x25A2,
    # Intel
    ('Intel', 'Intel(R) Arc(TM) A770 Graphics'): 0x56A0,
    ('Intel', 'Intel(R) Arc(TM) A750 Graphics'): 0x56A1,
    ('Intel', 'Intel(R) Arc(TM) Graphics'): 0x7D55,
    ('Intel', 'Intel(R) Iris(R) Xe Graphics'): 0x46A6,
    ('Intel', 'Intel(R) UHD Graphics 770'): 0x4680,
    ('Intel', 'Intel(R) UHD Graphics 730'): 0x4682,
    ('Intel', 'Intel(R) UHD Graphics 630'): 0x3E92,
    # AMD
    ('AMD', 'AMD Radeon RX 7900 XTX'): 0x744C,
    ('AMD', 'AMD Radeon RX 7900 XT'): 0x744C,
    ('AMD', 'AMD Radeon RX 7800 XT'): 0x747E,
    ('AMD', 'AMD Radeon RX 7700 XT'): 0x747E,
    ('AMD', 'AMD Radeon RX 7600 XT'): 0x7480,
    ('AMD', 'AMD Radeon RX 6800 XT'): 0x73BF,
    ('AMD', 'AMD Radeon(TM) 780M Graphics'): 0x15BF,
    ('AMD', 'AMD Radeon(TM) Graphics'): 0x1681,       # Radeon 680M (Ryzen 6000): CAPTURED on a real Windows PC
    # --- added in fix 7 (older but still common cards, so a random profile is rarely a copy of the PC it runs on).  Every id below was
    # --- checked against the PCI-ID database (pci-ids.ucw.cz, version 2026.12.04); the marketing names come from the same listing.
    # NVIDIA desktop
    ('NVIDIA', 'NVIDIA GeForce GTX 1050 Ti'): 0x1C82,
    ('NVIDIA', 'NVIDIA GeForce GTX 1060 6GB'): 0x1C03,
    ('NVIDIA', 'NVIDIA GeForce GTX 1650'): 0x1F82,
    ('NVIDIA', 'NVIDIA GeForce GTX 1650 SUPER'): 0x2187,
    ('NVIDIA', 'NVIDIA GeForce GTX 1660'): 0x2184,
    ('NVIDIA', 'NVIDIA GeForce GTX 1660 Ti'): 0x2182,
    ('NVIDIA', 'NVIDIA GeForce RTX 2060'): 0x1F08,
    ('NVIDIA', 'NVIDIA GeForce RTX 2060 SUPER'): 0x1F06,
    ('NVIDIA', 'NVIDIA GeForce RTX 2070'): 0x1F02,
    ('NVIDIA', 'NVIDIA GeForce RTX 2070 SUPER'): 0x1E84,
    # NVIDIA laptop
    ('NVIDIA', 'NVIDIA GeForce RTX 3050 Ti Laptop GPU'): 0x25A0,
    ('NVIDIA', 'NVIDIA GeForce RTX 3060 Laptop GPU'): 0x2520,
    # Intel
    ('Intel', 'Intel(R) Arc(TM) A380 Graphics'): 0x56A5,
    ('Intel', 'Intel(R) Arc(TM) A580 Graphics'): 0x56A2,
    ('Intel', 'Intel(R) UHD Graphics 620'): 0x5917,
    # AMD desktop
    ('AMD', 'Radeon RX 570 Series'): 0x67DF,           # (the drivers of these two print no "AMD" in front: DxDiag and GPU-Z reports)
    ('AMD', 'Radeon RX 580 Series'): 0x67DF,
    ('AMD', 'AMD Radeon RX 5500 XT'): 0x7340,
    ('AMD', 'AMD Radeon RX 5700 XT'): 0x731F,
    ('AMD', 'AMD Radeon RX 6500 XT'): 0x743F,
    ('AMD', 'AMD Radeon RX 6600'): 0x73FF,
    ('AMD', 'AMD Radeon RX 6600 XT'): 0x73FF,
    ('AMD', 'AMD Radeon RX 6650 XT'): 0x73EF,
    ('AMD', 'AMD Radeon RX 6700 XT'): 0x73DF,
    ('AMD', 'AMD Radeon RX 7600'): 0x7480,
    # --- added in wave 5: more cards of the RDNA 2 family (Radeon RX 6000), so that a PC with one of them has enough relatives to choose from.  Every id was checked
    # --- against the PCI-ID database (github.com/pciutils/pciids, version 2026.12.27).
    ('AMD', 'AMD Radeon RX 6400'): 0x743F,
    ('AMD', 'AMD Radeon RX 6750 XT'): 0x73DF,
    ('AMD', 'AMD Radeon RX 6800'): 0x73BF,
    ('AMD', 'AMD Radeon RX 6900 XT'): 0x73BF,
    ('AMD', 'AMD Radeon RX 6950 XT'): 0x73A5,
    ('AMD', 'AMD Radeon RX 6500M'): 0x743F,
    ('AMD', 'AMD Radeon RX 6600M'): 0x73FF,
    ('AMD', 'AMD Radeon RX 6700M'): 0x73DF,
    ('AMD', 'AMD Radeon RX 6800M'): 0x73DF,
}

# One name, several chips: Chrome prints the same name for them and only the id differs.  Rows in profile_rules._GPU_ROWS_FIX7 that need
# another id than the one PCI_IDS holds for their name carry it themselves; these are the ids they use (checked against the same listing).
SHARED_NAME_IDS = {
    ('AMD', 'AMD Radeon(TM) Graphics'): {0x1681: 'Rembrandt (Ryzen 6000)', 0x1638: 'Cezanne (Ryzen 5000)', 0x1636: 'Renoir (Ryzen 4000)',
                                        0x164E: 'Raphael (Ryzen 7000, desktop)'},
    ('Intel', 'Intel(R) Iris(R) Xe Graphics'): {0x46A6: 'Alder Lake-P', 0x9A49: '11th Gen (Tiger Lake)'},
    ('Intel', 'Intel(R) UHD Graphics 730'): {0x4682: 'Alder Lake-S', 0x4C8B: 'Rocket Lake-S'},
    ('Intel', 'Intel(R) UHD Graphics 630'): {0x3E92: 'Coffee Lake-S (desktop)', 0x3E9B: 'Coffee Lake-H (laptop)'},
}

# Entries I am less sure of than the rest (several boards share a name, or I could not cross-check the id).  Capture
# them on a real machine before relying on them.
# Captured from a real Chrome on a real Windows PC (tests/mismatch_probe report), not read from a listing.
VERIFIED = {
    ('AMD', 'AMD Radeon(TM) Graphics'),
}

UNVERIFIED = {
    ('NVIDIA', 'NVIDIA GeForce RTX 4050 Laptop GPU'), ('NVIDIA', 'NVIDIA GeForce RTX 3050 Laptop GPU'),
    ('NVIDIA', 'NVIDIA GeForce RTX 3060'), ('NVIDIA', 'NVIDIA GeForce RTX 3050'),
    ('Intel', 'Intel(R) Iris(R) Xe Graphics'), ('Intel', 'Intel(R) UHD Graphics 730'), ('Intel', 'Intel(R) UHD Graphics 630'),
    ('AMD', 'AMD Radeon RX 7700 XT'), ('AMD', 'AMD Radeon RX 7600 XT'),
    # the id is in the listing, the exact spelling Chrome prints for these (the laptop cards, the Arc names) follows the pattern of the other rows and is worth a
    # capture on a real machine
    ('AMD', 'AMD Radeon RX 6500M'), ('AMD', 'AMD Radeon RX 6600M'), ('AMD', 'AMD Radeon RX 6700M'), ('AMD', 'AMD Radeon RX 6800M'),
    ('NVIDIA', 'NVIDIA GeForce RTX 3050 Ti Laptop GPU'), ('NVIDIA', 'NVIDIA GeForce RTX 3060 Laptop GPU'),
    ('Intel', 'Intel(R) Arc(TM) A380 Graphics'), ('Intel', 'Intel(R) Arc(TM) A580 Graphics'), ('Intel', 'Intel(R) UHD Graphics 620'),
}

_WIN_OLD = re.compile(r'^ANGLE \((?P<v>[^,()]+), (?P<name>.+?) Direct3D11 vs_5_0 ps_5_0\)$')
_WIN_REAL = re.compile(r'^ANGLE \((?P<v>[^,()]+), (?P<name>.+?) \(0x(?P<id>[0-9A-Fa-f]{8})\) Direct3D11 vs_\d_\d ps_\d_\d, D3D11\)$')
LINUX_NVIDIA_DRIVER = '535.154.05'


# Names older GhostCore versions wrote that a real Chrome does not print: they are rewritten to the real name.
NAME_ALIASES = {
    ('AMD', 'AMD Radeon 780M Graphics'): 'AMD Radeon(TM) 780M Graphics',
    ('AMD', 'AMD Radeon RX 570 Series'): 'Radeon RX 570 Series',
    ('AMD', 'AMD Radeon RX 580 Series'): 'Radeon RX 580 Series',
}


def windows_renderer(angle_vendor, name, dev=None):
    """Chrome's Windows renderer string, or None when no PCI id is known for this GPU.  `dev` picks another chip that prints the same
    name (SHARED_NAME_IDS); without it the id PCI_IDS holds for the name is used."""
    name = NAME_ALIASES.get((angle_vendor, name), name)
    if dev is None:
        dev = PCI_IDS.get((angle_vendor, name))
    if dev is None:
        return None
    return f'ANGLE ({angle_vendor}, {name} (0x{dev:08X}) Direct3D11 vs_5_0 ps_5_0, D3D11)'


def os_family(useragent):
    """'windows' for a Windows user agent, 'other' for anything else (unsupported), '' when there is no user agent."""
    ua = str(useragent or '')
    if not ua:
        return ''
    return 'windows' if 'Windows' in ua else 'other'


def is_real_shape(vendor, renderer):
    """True when the pair already looks like what current Chrome reports on Windows."""
    m = _WIN_REAL.match(str(renderer or ''))
    return bool(m) and vendor == f"Google Inc. ({m.group('v')})"


def normalize(vendor, renderer, useragent=''):
    """(vendor, renderer, note): the pair as Chrome would report it.  `note` is '' when nothing had to change, a short
    sentence when it was rewritten, or a warning when the GPU is not in PCI_IDS (the pair is then returned unchanged)."""
    vendor, renderer = str(vendor or ''), str(renderer or '')
    family = os_family(useragent)

    if is_real_shape(vendor, renderer):
        m = _WIN_REAL.match(renderer)
        alias = NAME_ALIASES.get((m.group('v'), m.group('name')))
        if alias:
            real = windows_renderer(m.group('v'), alias)
            if real:
                return vendor, real, 'GPU name rewritten to the one Chrome prints'
        return vendor, renderer, ''

    if family == 'other' or 'Metal Renderer' in renderer or 'OpenGL' in renderer:
        return vendor, renderer, 'WARNING: GhostCore only supports Windows profiles; this GPU string is not a Windows (Direct3D 11) one'

    m = _WIN_OLD.match(renderer)
    if m:
        v, name = m.group('v'), m.group('name')
        real = windows_renderer(v, name)
        if real is None:
            return vendor, renderer, f'WARNING: no PCI id known for "{name}"; capture it from a real machine (tools/capture.html)'
        return f'Google Inc. ({v})', real, 'GPU string rewritten to the form current Chrome reports (device id, ", D3D11")'
    return vendor, renderer, ''


# --- WebGPU adapter info ---------------------------------------------------------------------------------------------
# Chrome reports GPUAdapterInfo.vendor / .architecture from Dawn's own table (src/dawn/gpu_info.json, copied below for
# NVIDIA, AMD and Intel): the name is lower-cased with spaces turned into hyphens and chosen from the PCI device id with
# the mask shown.  GhostCore derives both values from the "(0x........)" id inside the claimed WebGL renderer string so
# that WebGL and WebGPU always describe the same GPU.  Chrome leaves .device and .description empty unless the
# "WebGPU developer features" flag is on, so those are never touched.
_DAWN = {
    'nvidia': (
        (0xffffff00, {
            'fermi': (0xd00,),
            'kepler': (0xf00, 0x1000, 0x1100, 0x1200,),
            'maxwell': (0x1300, 0x1400, 0x1600, 0x1700,),
            'pascal': (0x1500, 0x1b00, 0x1c00, 0x1d00,),
            'turing': (0x1e00, 0x1f00, 0x2100,),
            'ampere': (0x2000, 0x2200, 0x2400, 0x2500,),
            'lovelace': (0x2600, 0x2700, 0x2800,),
            'blackwell': (0x2b00, 0x2c00, 0x2d00, 0x2f00,),
        }),
    ),
    'amd': (
        (0xfff0, {
            'terascale-2': (0x6730, 0x6740, 0x6750, 0x6780,),
            'gcn-1': (0x1300, 0x1310, 0x6600, 0x6610, 0x6660, 0x6790, 0x6800, 0x6810, 0x6820, 0x6830,),
            'gcn-2': (0x6640, 0x6650, 0x67a0, 0x67b0, 0x9830, 0x9850,),
            'gcn-3': (0x6900, 0x6920, 0x6930, 0x7300, 0x9870, 0x98e0,),
            'gcn-4': (0x67c0, 0x67d0, 0x67e0, 0x67f0, 0x6940, 0x6980, 0x6990, 0x6fd0, 0x9920,),
            'gcn-5': (0x15d0, 0x66a0, 0x6860, 0x6870, 0x69a0,),
            'rdna-1': (0x7310, 0x7340, 0x7360,),
            'rdna-2': (0x13c0, 0x13f0, 0x1430, 0x15e0, 0x1640, 0x1680, 0x73a0, 0x73b0, 0x73d0, 0x73e0, 0x73f0, 0x7400, 0x7420, 0x7430,),
            'rdna-3': (0x1110, 0x1500, 0x1580, 0x15b0, 0x15c0, 0x1900, 0x7440, 0x7450, 0x7470, 0x7480,),
            'rdna-4': (0x7550, 0x7590,),
            'cdna-1': (0x7380,),
        }),
        (0xffff, {
            'gcn-5': (0x1636, 0x1638,),
            'rdna-2': (0x163f,),
        }),
    ),
    'intel': (
        (0xff00, {
            'gen-7': (0x100, 0x400, 0xa00, 0xc00, 0xd00, 0xf00,),
            'gen-8': (0x1600, 0x2200,),
            'gen-9': (0x1900, 0x3100, 0x3e00, 0x5900, 0x5a00, 0x8700, 0x9b00,),
            'gen-11': (0x4500, 0x4e00, 0x8a00, 0x9800,),
            'gen-12-lp': (0x4600, 0x4900, 0x4c00, 0x9a00, 0xa700,),
            'gen-12-hp': (0x4f00, 0x5600,),
            'xe-lpg': (0x7d00, 0xb600,),
            'xe-2-lpg': (0x6400,),
            'xe-2-hpg': (0xe200,),
            'xe-3-lpg': (0xb000,),
            'xe-3-lpg-xs': (0xfd00,),
        }),
    ),
}


def webgpu_adapter(renderer):
    """(vendor, architecture) exactly as Chrome's GPUAdapterInfo would report them for this ANGLE renderer string.
    ('', '') when the string has no recognisable vendor; architecture is '' when Dawn has no entry for the device id."""
    m = _WIN_REAL.match(str(renderer or ''))
    if not m:
        return '', ''
    vendor = m.group('v').strip().lower()
    if vendor not in _DAWN:
        return '', ''
    dev = int(m.group('id'), 16)
    for mask, archs in _DAWN[vendor]:
        for arch, ids in archs.items():
            if (dev & mask) in ids:
                return vendor, arch
    return vendor, ''
