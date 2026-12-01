#!/usr/bin/env python3
"""Rule group "generic": the game-independent rules of loop/generic_rules.py (missing relatives of the names already
known: numbers, endings, token swaps, sibling folders).

    python generic.py gen                # candidates on stdout -> hashprobe
    python generic.py gen-batch <file>   # the same as products for `namehash batch`
    python generic.py count              # candidates per rule

This is the starter module for a game with no rules of its own yet: copy it into games/<id>/rules/ unchanged (the
game id comes from the folder it sits in). Add game-specific modules next to it (same commands; see loop/rulelib.py),
for example material -> texture names once the materials can be read.
"""
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
_d = _here
while not os.path.isfile(os.path.join(_d, 'loop', 'paths.py')):
    _d = os.path.dirname(_d)
sys.path.insert(0, os.path.join(_d, 'loop'))
# the game is this file's games/<id>/ folder
os.environ.setdefault('STINGRAY_GAME', os.path.relpath(_here, os.path.join(_d, 'games')).split(os.sep)[0])
import paths  # noqa: E402,F401
import generic_rules  # noqa: E402

if __name__ == '__main__':
    generic_rules.main()
