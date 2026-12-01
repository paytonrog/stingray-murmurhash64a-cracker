# Animations and state-machine names

Status: open
Targets: `animation` resources (10,855; **3,087** unnamed) and state-machine state/event names (thin32 / 64-bit
`sm_state`; 3,203 of 6,826 states unresolved, `work/hd2/context/animations/sm_state_targets.tsv`).

## Known patterns
- Token grammar per state machine: `<SM folder>/<t1>_[<t2>_][<t3>_]<≤8 solved>` with t = the SM's top tokens
  (gpusolve).
- Slot middle-solve: `<folder>/<prefix of a known name>[<tok>_]<U ≤8>_<suffix of a known name>`.
- Families: `walk_<n>mps_<dir>[_turn_<deg>]`, `add_hit_<size>_<dir>_N`, `<grenade>_arming[_prone_<dir>]`,
  `extraction_altN_{enter,loop,exit}_0N`, states `BASE/Launch|Drop|Extraction/*_altN_NN[_loop]`, `vehicles/FRV/*`.
- Rare real words found only in review files: sustain, carbine, nodoor, chinup, burpees, pushups, dismay.

## Ruled out (plants found)
- Avatar folder discovery: 4,088 known dirs × U × state tails; 485 helldiver dirs × word × U (lower body still
  unplaced). Same for 14 big state machines. fp avatar reload folders.
- Thin32 event grammars (13G + 5.5G): hits ≈ chance; ~200 real-looking events are probable only.

## Rules
`animations.py` R17 (un-/de- antonyms), R19 (family grid).

## Open leads
1. Avatar lower body (1,835): two-level word folders, or a shared humanoid root.
2. Slot reruns for conscript/soldier/seaf/officers after each merge, with K=300 (the optional `<tok>_` of the
   slot middle-solve drawn from the 300 most frequent tokens of the state machine's names; see the gpusolve
   shapes in `animations.py`).
3. Probable events as state-tail endings.
4. The two SMs with no folder (6f640ac6a0263c9f, ab6705c217398b6c).
Note: keep gpusolve `-ends` lists ≤150 lines; filter middle-solve chance floods (every token a real word).
