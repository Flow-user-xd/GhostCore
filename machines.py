"""Machines captured from real PCs, beside the ones in profile_rules.py.  Written by
    python tools/capture_to_preset.py capture.json --cpu "Core i7-13700H" --ram 32 --add
Every row has to pass profile_rules.machine_problem (the tool and tests/test_capture.py ask it)."""

ROWS = (
    # id, category, CPU, threads, memory in GB, graphics card (a key of profile_rules.GPUS), screen
)
