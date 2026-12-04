# Changelog
||
## 0.3.53||
- Post-mirror unfreeze: after each mirror POST (copy and per-LED modes), send a follow-up `frz:false` so WLED's auto-freeze-on-fx-change doesn't leave the secondary stuck black despite `on:true`.
## 0.3.40||
- Fix Hue bridge crash on every apply: `normalise_entities` was used but never imported (NameError at hue_bridge.py line 38). Hue now changes again.
- Govee, Hue, and Twinkly no longer return early on `static_colors` (WLED-only). All three now pick a seasonal scene in static and variegated modes instead of silently skipping — Govee was changed on only 3 of 14 applies before this.
- Serialize concurrent look applies with an `asyncio.Lock` so two applies firing close together (e.g. 0.1s apart) don't drop Govee scenes.
- `normalise_hosts` dedupes by host: when the same host appears as both a copy host and a per-LED host, `per_led` wins instead of mirroring twice.
## 0.3.39||
- Static colors and variegated colors modes now respect the Festive colors only toggle: Christmas palettes filter to red/green/white when festive_only is on (default on), and honor it when turned off. Applies to random/static/variegated/mix look application modes.
## 0.3.38||
- Variegated colors: WLED's "i" array indexes relative to each segment's own start, so subtract the segment's absolute start offset. Segments starting above LED 0 (e.g. Eaveglow zones fascia/peaks) now color correctly instead of shifting into the wrong LEDs. A chunk split mid-segment also keeps its relative start right.
- Per-LED mirror: each chunk now sends start/stop so WLED knows which LEDs the "i" array addresses, instead of falling back to segment 0's existing (possibly shorter) range. i[0] is relative to segment start (0).
- Chunk size raised 300 -> 1000 (~9 KB, still under WLED's ~16 KB cap), so a 339-LED strip applies in one POST instead of two.
## 0.3.37||
- Variegated colors: one WLED segment per original segment using the per-LED `i` array ([start, "RRGGBB", ...], fx 0) instead of one sub-segment per LED, keeping POST bodies small enough to avoid WLED's 413 "payload too large" error on large strips
- Chunk large strips across multiple payloads so any single segment over 300 LEDs is split into POST bodies under WLED's ~16 KB limit

## 0.3.36||
- active_holiday returns a matched special date even when its looks list is empty, so special-date looks no longer fall through to seasons → normal/white
- Unknown-color warning now goes to the HA logger instead of stderr (compiler.py)

## 0.3.35||
- Fix saved config-entry options clobbering default palettes: _options() now deep-merges CONF_STATIC_COLORS_PAL so pre-existing installs that lack the new holidays (diwali, hanukkah, mardi_gras, memorial_day, new_year, pride, cinco_de_mayo) get them instead of falling back to normal/white
- Saved palettes still win for holidays you edited

## 0.3.34||
- Fix KeyError: 'looks' when autopilot is enabled: scheduler._apply now passes holidays grouped with their looks (via holidays_from_library) to active_holiday instead of raw library rules
- Add regression tests covering holidays_from_library grouping, active_holiday from a raw library, and autopilot-disabled returning None

## 0.3.33||
- Per-LED mirror now uses the active holiday season (computed in _apply) instead of defaulting to normal, so per-LED secondaries show holiday colors not white
- Add static color palettes for the 7 library holidays that lacked one: diwali, hanukkah, mardi_gras, memorial_day, new_year, pride, cinco_de_mayo
- Add tests covering each new holiday palette in static and variegated modes, plus unknown-holiday fallback to white

## 0.3.32||
- Fix static colors showing white: resolve color-name palettes to RGB via `resolve_color()` (used by static, variegated, and per-LED mirror modes); warn to stderr on unknown color names, falling back to white
- Pass the active holiday/season through coordinator data instead of defaulting to `"normal"`, so static/variegated/mix modes use the correct holiday palette
- Add palettes for easter, st_patricks, and july_4th; holidays without a configured palette fall back to `normal` (then white)
- Festive palette filter now requires red+green (red+white alone no longer qualifies)
- Add tests for color-name resolution, static/variegated palettes per holiday, and unknown-holiday fallback

## 0.3.27||
- Add **Mirror brightness to secondary WLED hosts** toggle (on by default): copy-mode mirroring sends `bri` from the main controller only when the toggle is on. Turn it off to keep each secondary's brightness independent — on/off, segments, effect, and palette still mirror. With the toggle off the state payload omits `bri` entirely instead of sending `null`.
## 0.3.26||
- Fix: config flow and coordinator no longer fail when `/eaveglow.json` is intermittently unavailable — it is now non-fatal; only `/json` is required to connect/poll
## 0.3.25||
- Test release to verify GitHub/HACS release indexing
## 0.3.24||
- Add Hue scenes support per season: per-season Hue scene multi-select dropdowns in config flow; HueBridge applies configured Hue scene (`scene.turn_on`) before falling back to Hue effect for each season; new `hue_scenes.py` helper and `tests/test_hue_scenes.py` (7 tests)
## 0.3.23||
- Mirror hosts: split into two UI fields — "Secondary WLED hosts (copy mode)" and "Per-LED WLED hosts (comma-separated)". Plain host names mirror the main's look; per-LED hosts give each LED its own color from the season's palette (replaces `host:per_led` suffix)
## 0.3.22||
- Mirror hosts: per-LED mode now configurable in the UI — enter `host:per_led` in the Mirror Hosts field to give each LED on a secondary WLED controller its own color from the season's palette (plain host name = copy mode, unchanged)
## 0.3.21||
- Fix: config flow options form 500 error — moved field description from `cv.multi_select()` to `vol.Optional()` where it belongs

## 0.3.20||
- Christmas default palette adds blue and silver (alongside red, green, gold, white, orange, purple)

## 0.3.19||
- Static color palette fields are now a color-name select list (dropdown) instead of free-text RGB triplets
- Default colors use color names (e.g. christmas: red;green;gold;white;orange;purple)
- 25 color names available: red, green, blue, white, black, yellow, cyan, magenta, orange, purple, pink, gold, silver, lime, teal, navy, maroon, olive, aqua, fuchsia, warm_white, cool_white, brown, sienna
- Existing RGB triplet palettes are converted to names on display where a match exists

## 0.3.18||
- Static color palette fields now accept color names (red, green, blue, gold, warm_white, etc.) in addition to RGB triplets (255,0,0;0,255,0;...)
- Per-season palette fields show inline description with examples
- Invalid palette entries are silently skipped instead of erroring

## 0.3.17||
- Make look mode labels self-descriptive: "Look selection mode — how looks are chosen from the library" and "Look application mode — how looks are applied to your lights"
- Expand per-field descriptions so each mode explains what it does (random/exact/adapted, random/static/variegated/mix)

## 0.3.16||
- Add variegated look application mode: mixed colors per LED across all lights on the WLED controller, drawn from the season's static color palette. Each LED gets its own 1-LED sub-segment with a random palette color.
- Look application mode options now: random, static, variegated, mix.
- Govee/Hue/Twinkly bridges skip variegated colors events (WLED-only), same as static colors.

## 0.3.15||
- Split look mode into two distinct settings: "Look selection mode" (random/exact/adapted — how looks are chosen from the library) and "Look application mode" (random/static/mix — how looks are applied), with descriptive tooltips on each
- Add per-field descriptions to integration options so each setting explains what it does
- Fix look_mode options field showing raw key name instead of "Look application mode"

## 0.3.14||
- Add look modes: random/static/mix — mix randomly chooses between random and static per look cycle
- Add static colors mode: WLED-only solid colors from per-season static color palettes (semicolon-separated RGB triplets). Govee/Hue/Twinkly bridges skip static colors events.
- Add per-LED mirror mode for secondary WLED hosts: reads target LED count via /json/info, sets each LED to a random static palette color via /json/state segments. Mirror hosts are dict entries {host, mode}; plain strings default to copy mode.
- Fix valentine -> valentines static palette key so Valentine's Day palette matches the season key used everywhere else.
||
## 0.3.13
|
- Fix Hue discovery so individual Hue lights (not just groups) are found. Changed platform match from exact `== "hue"` to case-insensitive substring `"hue" in platform`, matching the Govee discovery pattern.
|
## 0.3.12
|
- Add Hue lighting support alongside Twinkly and Govee. Hue lights are discovered from registered HA light entities, can be explicitly selected (auto-discovery only when no list configured), support per-season Hue effects, and have their own Hue auto toggle that follows the same pattern as Twinkly/Govee.
|
## 0.3.11
|
- Fix Twinkly and Govee lights turning on despite being unchecked in the options. When an entity list is explicitly configured, it is now respected exactly instead of being overridden by auto-discovery. Auto-discovery only runs when no entity list has been configured yet.

## 0.3.10

- Align the **Scheduler enabled** switch with the scheduler runtime state so it reflects whether the schedule is actually running. Toggling it now starts/stops the scheduler directly instead of writing options (which reloaded the integration). The switch shows On while schedules are being applied and Off once stopped.

## 0.3.9

- Fix **Stop schedule** so it actually stops the automatic schedule and does not reschedule looks after being pressed. The scheduler now tracks a runtime enabled flag; `Stop` clears it and `_schedule_next()` refuses to reschedule once stopped.

## 0.2.1

- Rename the integration display name to **Holiday Light Scheduler & Sync** so the built-in scheduler is discoverable. The internal domain, folder and entity IDs remain `holiday_light_sync`.

## 0.2.0

- Add per-entry **Look library source**: auto, bundled, controller or custom URL.
- Auto mode reads the controller's Eaveglow-Web version and fetches the matching GitHub tag's library, with bundled fallback.
- `/eaveglow.json` remains the only required Eaveglow file.

## 0.1.14

- Accept IPv4 addresses, hostnames, `*.local` names, FQDNs and pasted `http://` prefixes in the main controller and mirror host fields.

## 0.1.13

- Add a **Reconfigure** flow so the main Eaveglow/WLED controller host can be changed from the Home Assistant UI without removing the integration.

## 0.1.12

- Fix **Apply look (dry run)** on HA 2026.11 by using the persistent notification service instead of removed `hass.components`.

## 0.1.11

- Enforce the look cutoff in `_apply()` for every scheduled callback, including the sunset callback HA fires after a restart. Only manual Apply look now can turn lights on after cutoff.

## 0.1.10

- Skip interval look applications once the cutoff time is reached, so WLED's 23:00 off timer is not overridden by a late scheduled look.
- Add **Auto-sync palette files to secondary WLED hosts** toggle (on by default); uploads only changed palette files on each look cycle.

## 0.1.9

- Mirror applied looks to any number of secondary WLED controllers listed in the options.
- Copy palette IDs exactly when the target has matching custom palette files; otherwise map by color family to a built-in palette.
- Add **Sync palettes to mirrored WLED hosts** toggle.
- Add `scripts/sync_wled_palettes.py` to copy custom palette files from main to secondaries.

## 0.1.8

- Festive palette rule now allows blue and other colors as long as the palette contains red+green or red+white.
- Load ★ palette stops from the live Eaveglow library so color checks use real palette colors.
- Fix ★ palette lookup and widen the green threshold so `C9` and similar red/green palettes qualify.

## 0.1.7

- Restrict adapted Christmas palettes to red/green/white too, so blue/white palettes cannot reappear through the recipe path.

## 0.1.6

- Fix adapted looks dropping `start`/`stop` from segments, which caused WLED to collapse the saved 20-zone layout to 1 segment.
- Move Govee scene discovery off the HA event loop.

## 0.1.5

- Remove blue/white **Winter Wonderland** from the strict festive list, so "red/green/white only" truly excludes blue winter looks.

## 0.1.4

- Add **Festive colors only (red/green/white Christmas)** toggle, on by default.
- Restricts Christmas look selection to red/green/white looks; disable it to allow green/gold, warm, ice-blue and other winter looks.

## 0.1.3

- Per-season Govee scene fields are now multi-select; HA rotates through the chosen scenes on each look application.
- Options form also reads saved `govee_connect` scenes so dropdowns populate before HA finishes exposing the entity's effect list.

## 0.1.2

- Support multiple Govee lights and auto-discovery of Govee light entities already registered in HA.
- Per-season scenes are applied to all selected/discovered lights; legacy single-entity setting is migrated.

## 0.1.1

- Fix options flow on HA 2026.11 by removing deprecated manual `self.config_entry` assignment.

## 0.1.0

- Initial HACS-ready scaffold.
- Config flow and options flow for controller address, timing, mode and ranges.
- Coordinator for controller settings, look library, WLED state, effects, palettes and custom palette IDs.
- Vendored compiler with golden tests against the Eaveglow TypeScript output.
- In-process sunset/random-interval scheduler and settings entities.
- `apply_look` service and Apply now / dry-run buttons.
- Optional Govee scene bridge with per-season scene selection.
