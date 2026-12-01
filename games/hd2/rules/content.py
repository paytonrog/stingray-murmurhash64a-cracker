#!/usr/bin/env python3
"""Content-read rules as a gpuloop gen stream (CPU, a few seconds a round).

    python content.py gen    # the names games/hd2/content_rules.py derives from the unnamed resources' bytes

The rules (objective marker units, poi prefabs, physics path tails) live in content_rules.py; they read the unnamed
units / prefabs / physics files (dumps cached in work/hd2/context/content_rules/) and hash every candidate
themselves, so this stream only prints names that are already verified against the unnamed set. Each round sees the
names merged in the rounds before (a newly named unit is a new placed-unit reference for poi, a new folder for phys).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402,F401  (puts games/hd2/ on the path)
import content_rules  # noqa: E402


def gen():
    for _, name in sorted(content_rules.run('all').items()):
        sys.stdout.write(name + '\n')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    {'gen': gen}[cmd]()
