# UI textures

Status: exhausted (leftovers have no leaf hint)
Targets: textures and materials in the UI archives (`packages/content/ui_{shared,ship,mission,title}`, the
`hud_*` packages, and archives whose named files are mostly under `content/ui/`): **718** textures and **563**
materials unnamed.

## Known patterns
- Item tables in game.dll list each icon hash next to the item's loc id, often next to thin32 of the icon's own leaf.
  The thin32 confirms a guessed leaf (binary.py rule; needs a game.dll image, optional).
- `content/ui/shared/input/axis_{left,right}_stick{,_udlr,_lr,_ud,_r,_l,_u,_d}`, `axis_mouse_wheel{,_ud,_u,_d}`
- `content/ui/mission/hud/wheel/comms/comms_{yes,no,sorry,thanks,mark,supplies,follow,wait}`
- `.../shared/emote/emote_<leaf>` (thin32 at record +56 = thin32 of `emote_<leaf>`); `booster_<leaf>` (all 21 named)
- `content/ui/ship/menu/shared/victory_pose/victorypose_<x>`
- `content/ui/shared/assignment/{major_order_icon,campaign_icon_<x>}`
- `objective_<faction>_<x>` with faction `bot|il|cy|bug|gen`
- old player cards: `content/ui/ship/menu/shared/card/<codename>_card_<n>` (launch, base, surveillance,
  arctic_troopers, explosive_expansion, jungle_fighter)
- `content/ui/ship/menu/dss/{icon_dss_,dss_preview_}<action>`; `presence_<facility>`

## Ruled out
- Emote / victory-pose silhouette textures: two-level folders (3k words each) × known leaves × suffix word — 3.4e13
- Ranks: two-level folders × rank names/numbers — 5.9e11
- Warbond images: two-level folders × warbond codes and suffixes — 2.8e11
- `emote_` + up to 4 words (top 3k) — 4.1e12+ (only `fire_in_the_hole`); `victorypose_` + 3 words — nothing new
- Weather icons, ship modules: two-level folders × prefix × word × suffix — 1.1e12
- Super Credit packs, operation images (432x144), titles and old cards as snake-case display names — nothing

## Notes
- Remaining silhouettes, warbond, title and rank art have no leaf hint; 10 emote/pose records with thin32 left
  for hand-made slang lists (gpusolve + thin32 check). Untried: dictionary words (`scripts/fetch_wordlists.py`).

## Open leads
1. Warbond images with the card codenames above as words.
2. Remaining old cards as 2–3-word codenames (Steeled Veterans, Cutting Edge, Freedom's Flame, Chemical Agents).
3. More DSS actions; planet preview overrides (356x120) reusing the facility words.
4. Remaining emotes: Test of Conviction, Diplomatic Handshake, Enthusiastic Mirth (slang words, not loc words).
