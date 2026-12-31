## 0.5.49
- Change: **the per-LED mirror no longer power-on-POSTs hosts that are already on** — the mirror now reads the host's `/json/state` first (a quick GET) and only sends the power-on POST plus its settle pause when the host actually reports off (or doesn't answer). Secondaries that are already lit no longer pay an extra request + 0.5s per host per apply. Recovery reposts keep the unconditional power-on (they run once per power loss).
- Tests: per-LED mirror tests cover both power states; the mirror/recovery/poll test classes no longer wait out the scheduler's real delays (suite ~19s → ~10s).

## 0.5.48
- Change: **one dead light no longer stalls every apply for 90s** — the pre-apply endpoint wait waited the full configured timeout (default 90s) for the main WLED *and* every bridge-driven light before painting anything. A single unavailable light (typically a wall-switched-off Hue bulb, which stays unavailable indefinitely) made every apply — scheduled or Apply-look-now — sit unpainted for 90s, and a second button press during the wait was ignored (apply lock). Bridge lights now get only a 10s budget, then a warning names them and the apply proceeds; the main WLED keeps the full timeout.
- Tests: dead-light budget tests (stall capped at two polls with a warning; recovery inside the budget warns nothing).

## 0.5.47
- Fix: **dark main on WLED 16 after a turn-off or reboot** — WLED 16 (seen on 16.1) does not render individual-LED (`"i"`) painting from the same request that powers the strip on from off, so the first apply after the end-of-show turn-off or a controller reboot left the main black while the mirrors lit. Applies now power the main on first and let it settle before any look is posted; per-LED mirrors and power-loss recovery reposts do the same for secondary hosts.
- Tests: power-on ordering tests for the main apply, per-LED mirror and recovery repost; the debounce test runs against a fixed clock instead of failing when the suite runs between 23:00 and midnight UTC.

## 0.5.46
- Fix: **end-of-show turn-off now covers auto-discovered Hue/Twinkly/Govee lights** — turn-off only read the explicit entity selections and skipped each bridge when its list was empty, while the apply path falls back to auto-discovery when the explicit selection is empty. Lights painted by every look were left on at cutoff (and at the morning window's sunrise close); they are now resolved through the same `target_entities()` the apply path uses, so anything an apply switched on is also switched off at end of show.
- Tests: regression test proving that with an empty explicit Hue selection, the turn-off targets the bridge's auto-discovered entities.
- Docs: README and this changelog updated for 0.5.45, which shipped without doc entries.

## 0.5.45
- Fix: **effect mirror to secondaries left a dark segment behind a powered-on master** — `_mirror_main_effect` built its segment payload without the `on` flag and posted master-on only, so after 0.5.41's segment-level turn-off the copy hosts kept a dark segment (same class of bug as the planner fix in 0.5.43, on the effect-mirror path). Mirror payloads now switch the segments on explicitly.

## 0.5.44
- Change: **turn-off no longer posts `bri: 0`** — master off plus the per-segment off (0.5.41) is what switches the strip off, and a reported bri 0 could be misread by apply paths as unset, or re-posted as 0 (a dark strip). WLED keeps its brightness value while off, so master off + segments off leaves brightness 255 intact and a later `on: true` apply works as before.
- Fix: the saved-layout restore read brightness with `get("bri", 255)`, which kept a 0 if one was ever reported; it now falls back to 255 on falsy values like every other read.
- Tests: two tests for the 0.5.42 read-back/retry verification — a host that needs the retry, and a host that stays lit and must be named in the warning.
- Docs: entries for 0.5.40–0.5.43 added.

## 0.5.43
- Fix: **dark main after turn-off in favorite-effects mode** — `wled_effect_no_segments` only changed each segment's effect/colors and never re-enabled it. Since 0.5.41 the turn-off switches every segment off explicitly, so the first apply after a turn-off left the main WLED dark (master on, all segments off) while Hue bulbs and per-LED hosts lit normally. Applies now switch the segments back on.

## 0.5.42
- Add: **turn-off verification** — after turning everything off, the result is read back instead of trusting HTTP 200s. WLED hosts are checked via `/json/state` (master power + every segment); anything still lit gets one re-sent off payload, then a warning naming the host. Hue/Twinkly/Govee entities and switches are checked in HA's state registry after the turn-off; anything still on gets one retry, then a warning listing the entities.

## 0.5.41
- Fix: **secondaries staying lit after turn-off** — WLED 0.15.4 (ESP8266) keeps segments' `on: true` flag when only the master power is switched off, so mirror hosts stayed lit night after night while their API reported off. Turn-off now switches every lit segment off explicitly (master off too), with a master-only fallback if the state fetch fails.

## 0.5.40
- Change: **chain-health warnings are logged once per stale condition** — the re-arm messages no longer repeat on every 60-second poll while the condition persists (warning state resets on restart and at each window start).
- Docs: CHANGELOG now documents 0.5.19–0.5.39; README reflects the current safety nets.

## 0.5.39
- Fix: **a restart during the evening show now resumes the interval chain** — previously `_schedule_sunset` skipped to tomorrow, leaving the show running with no interval looks and no cutoff turn-off. When the persisted show-active flag is set and the evening window is open at startup, the chain resumes (no look is painted at startup).
- Add: **periodic chain-health check** — the 60-second reachability poll also re-arms a dead timer chain mid-window (evening or morning), so a lost timer without a restart no longer strands the lights on.
- Change: failed turn-offs keep the show-active flag set, so the next startup retries instead of forgetting the lights are on.

## 0.5.38
- Fix: **a missing-sunrise retry no longer opens the morning window** — if astral data was unavailable, the hourly retry started the window, which was then closed immediately (an on/off cycle every hour). It now only reschedules.
- Fix: stopping the schedule clears the persisted show-active flag, so a later restart outside all windows can't turn lights off unexpectedly.

## 0.5.37
- Add: **persisted show-active safety net** — a flag records when the evening show or morning window is open; if HA died mid-window, the next startup turns everything off. Turn-off failures are logged instead of silently lost.
- Tests: every timer callback must be an `async def`, so a worker-thread timer can never silently kill a turn-off again.

## 0.5.36
- Fix: **the morning window's end ran its turn-off from a worker thread.** `async_call_later` executes sync callbacks in a thread, and Home Assistant 2026.12 blocks `hass.async_create_task` there — the turn-off coroutine was created but never awaited, leaving the lights on past sunrise. The sunrise end is now an async timer callback running on the event loop.

## 0.5.35
- Fix: **the morning schedule never turned the lights off.** The window end only turned off the switch entities — WLED and the Hue/Govee/Twinkly picks kept running. It now performs the full end-of-show turn-off, and a dedicated sunrise end-timer (independent of the interval chain, try/finally around applies) closes the window even after a failed apply or a restart mid-window (which now joins the running window instead of skipping to tomorrow).

## 0.5.34
- Change: **Hue "Holiday colors" deals from the running look's palette** — the look event now carries the chosen palette's gradient stops, and the deal prefers them over the static pool, so bulb colors match what the strip is displaying (fallback to the static pool when the palette has no known stops).

## 0.5.33
- Fix: services.yaml YAML parse error (unquoted JSON example in the `update_options` description) that logged a parse warning on every HA start.

## 0.5.32
- Fix: NameError in the `update_options` service (missing list initialization).

## 0.5.31
- Fix: `update_options` accepts any option key the config entry already stores (e.g. `favorite_effects`), not just keys with defaults.

## 0.5.30
- Add: **`holiday_light_scheduler_sync.update_options` service** — change integration options (favorites, Hue entities, mirror hosts, …) via a service call, applied immediately without restarting HA. Unknown option keys are rejected.

## 0.5.29
- Change: **mirrored effects carry the main's base colors** — secondary hosts receive the main's `col` and effect parameters (`c1`/`c2`/`c3`) along with the effect, so effects that draw from segment colors instead of the palette render identically on every host.

## 0.5.28
- Change: **favorite WLED effects rotate with shuffle-bag rules** — every favorite effect runs once before any repeats, and a fresh bag never starts with the previously used effect.

## 0.5.27
- Change: **Christmas palette rotation requires at least 2 distinct festive colors** (red/green/white) in addition to the pool-fit rule, so single-festive-color palettes like Candy, C9 and Sakura are never picked.

## 0.5.26
- Change: **palette rotation sticks to your color pool** — both look modes only pick palettes whose color stops all sit within a fit distance of the configured pool. If no candidate fits, the best-scored palette is used as before (rotation never empties out).

## 0.5.25
- Fix: **built-in holiday palettes (C9, C9 New, Candy, Sakura, Jul) applied palette id 0 — WLED's Default rainbow** — instead of their real ids. Built-in names now resolve against the main controller's palette list, and the mirror matches built-in palettes by name across WLED versions (16.x has 72 palettes, 0.15 has 71, ordered differently).

## 0.5.24
- Fix: **mirrored effects match by name, not by raw index.** WLED 16.x and 0.15 have different effect lists, so copying the main's raw fx index sent garbage to a secondary on a different version. Unavailable effects fall back to the color paths (copy: sampled look, per-LED: shuffle-bag deal).

## 0.5.23
- Housekeeping: the manifest version now tracks the release version (it had been left at 0.5.18 through v0.5.19–v0.5.22).

## 0.5.22
- Fix: **favorite-effect applies no longer force the main controller to 100% brightness** — the planner read a nonexistent "brightness" option that defaulted to 255; the main's current brightness is preserved across applies.

## 0.5.21
- Fix: **palette ids resolve per secondary host.** WLED 16.0.1 assigns custom palettes at id 200 − slot; WLED 0.15 uses 255 − slot. The mirror looks the palette up by name in the target's own custom palette files and falls back to the nearest built-in palette of the same color family — never an out-of-range id.

## 0.5.20
- Fix: **palette auto-sync could permanently skip a secondary.** Tracking is now per host: each secondary is skipped only when it already has the current palette set, so hosts added later or previously offline are caught up.

## 0.5.19
- Change: **palettes rotate on every apply in favorite-effect mode** — the planner always picked the top-scored palette, so every look landed on ★ Peppermint. The same rotation shuffle bag as season_palette mode is now shared, and dry runs peek without consuming the rotation.

## 0.5.18
- Fix: **the Hue and Twinkly light multi-selects keep their saved selection** — both rendered unchecked (they were built without their stored default), and saving the options would silently wipe the selection. They now pre-check the configured lights. Your saved Hue selection was never lost in storage — only the dialog display was wrong.

## 0.5.17
- Add: **"Holiday colors" for Hue bulbs** — a new pseudo-effect in the per-season Hue effect selectors. Instead of a bulb animation, the bridge deals one color per bulb from the holiday's pool via `rgb_color` (same shuffle-bag rules as the per-LED mirrors: pool exhausted before repeats, no two adjacent bulbs alike, festive mix enforced for Christmas). It's always offered, even when no bulb advertises native effects — previously the effect dropdown didn't render at all for such bulbs. Scenes still take priority when configured; real effects remain selectable alongside.

## 0.5.16
- Change: **the Hue lights multi-select is ordered by the Hue app name (A–Z)** instead of by entity id, so "Extended color light…" bulbs sort under their real names (Porch Lantern, Driveway, Flood…).
- Change: **the dry run now predicts the Hue behavior too** — it shows the configured Hue scene or effect for the active season, or states plainly "no scene/effect configured — they will not change" instead of staying silent while the bulbs do nothing.

## 0.5.15
- Fix: **Hue discovery targets actual lights, not rooms/zones** — Hue rooms and zones are exposed as light entities too; auto-discovery (effects, endpoint waits) now skips anything with a `hue_type` of room/zone/group, so a group and its members no longer both get the effect. Explicitly selected entities are still respected.
- Change: **the Hue lights multi-select shows the Hue app names** — each checkbox is labeled with the device's friendly name plus its entity id, e.g. "Porch Lantern 2 (light.extended_color_light_3)", so factory entity ids are recognizable.

## 0.5.14
- Change: **the dry-run button now reports the real next apply** — it plans through the scheduler's actual mode logic (configured look modes, mix rotation peeked without consuming it, holiday detection) instead of always planning a library look, and the notification lists each configured secondary with what it would do at that apply: per-LED hosts follow the main's effect or get the shuffle-bag deal, copy hosts follow the effect, replicate a multi-segment solid look, or copy directly. Govee/Twinkly scene predictions kept.

## 0.5.13
- Change: **copy mirrors run a uniform animated main look too** — when every main segment runs the same animated effect (favorite WLED effect, season palette), copy-mirror hosts now run that effect (same fx, palette, speed, intensity) instead of a frozen per-LED color snapshot. Mixed per-segment looks (library looks) and solid looks keep the existing replication behavior.

## 0.5.12
- Change: **per-LED mirrors join the show when the main runs an effect** — when the main's current effect is animated (fx ≠ 0), per-LED mirror hosts now run that same effect (same fx, palette, speed, intensity) instead of the solid color deal, so the secondaries read as part of the look. When the main shows solid colors (fx = 0, e.g. static/variegated), per-LED hosts keep the shuffle-bag deal as before: distinct colors, no adjacent repeats. Effect-mirror payloads are stored for power-loss recovery like color deals.

## 0.5.11
- Change: **favorite WLED effects follow the speed/intensity sliders** — `wled_effect_no_segments` now rolls one random speed and intensity from the configured Speed/Intensity min–max sliders per apply (the same sliders the library-look mode uses) and applies it to every segment, so the whole house runs the effect in step instead of keeping whatever speed the previous mode left.

## 0.5.10
- Change: **favorite WLED effects now wear the holiday** — `wled_effect_no_segments` sets every segment's palette to the best-scoring palette for the active holiday (same scoring as season_palette mode, ★ custom palettes resolved when installed on main) and carries up to 3 holiday pool colors as the effect's base colors. Palette-driven effects (Colorful, chases, etc.) render in holiday colors; the summary shows the chosen palette, e.g. "wled effect: Colorful (C9 New)".

## 0.5.9
- Change: **per-LED hosts always follow the per-LED rules** — no look mode may override them anymore. `season_palette` previously forced per-LED hosts into copy mode (they went flat red replicating the main's base colors) and the options flow silently wiped the per-LED host list when `season_palette` was the only checked look. Per-LED hosts now always get the shuffle-bag deal: distinct colors, no adjacent repeats, palette exhausted before repeats.
- Fix: **wled_effect_no_segments paints every segment** — the planner sent `fx` to segment 0 only, leaving segments 1–N on their previous effect (observed: 19 of 20 segments stale). It now emits one segment update per existing segment from the device snapshot.
- Change: **removed the legacy look-mode `select` entity** (random/exact/adapted dropdown, retired in 0.5.7 by the options-flow checkbox). The platform is gone; existing entries keep the legacy `mode` fallback in stored options until the next save.

## 0.5.8
- Remove "Mix" from the look-mode choices: checking 2+ modes already rotates between them each apply (stored "mix" options keep working).
- Fix: import CONF_ADAPT_LIBRARY in config_flow (options dialog crashed with HTTP 500).

# Changelog

## 0.5.7
- Change: **adapted looks are now one cohesive idea per apply** — `build_look()` previously ran a *different effect per zone family* (4–6 simultaneous effects), a *different palette per segment*, and *per-segment speed/intensity jitter* (±10), which read as visual noise. It now picks ONE palette, ONE effect (suited to the most zone families), and ONE shared speed/intensity roll for the whole house; per-zone identity comes from subtle tint variation and the palette's accents. Only the 1-LED apex accent zones differ: an animated effect on a single LED reads as random blinking, so they get Solid in the palette's brightest stop. Uniqueness per apply comes from the recipe/palette/effect draws, the shared rhythm roll, and the existing signature re-roll.
- Change: **the library-style dropdown is now a checkbox** — the unlabeled `mode` dropdown (random/exact/adapted) is replaced by a conditional **"Adapt library looks to your lights"** checkbox, rendered only when "Play library looks" (relabeled from "Random") is one of the checked paint styles. Off = faithful replay of authored looks; on = recipe rebuild tailored to your zones. The old coin-flip "random" is retired (adapted already differs every apply). Existing entries migrate automatically: `exact` → off, `adapted`/`random` → on; the legacy `mode` option keeps working as a read-only fallback and is removed from stored options on the next save.
- Tests: cohesive-build tests (one palette, one effect, shared rhythm; 1-LED accents Solid in a palette color), adapt-flag + legacy-fallback tests. 287 tests.

## 0.5.6
- Fix: **per-LED color dealing follows the two rules** — the variegated planner (main) and the per-LED mirror hosts now deal colors with a shuffle-bag (`deal_led_colors`): the holiday's full color list is exhausted before any color repeats, with a fresh shuffle each cycle (previously a fixed round-robin repeated the same `A B C A B C` order and the adjacency skip-ahead could double-use a color before another was spent), and no two adjacent LEDs ever share a color, including across cycle seams. `ensure_festive_mix` already kept the no-touching rule and is unchanged.
- Tests: 5 new tests — palette exhaustion, no adjacent matches (50 seeds incl. seams), equal usage counts, single-color fallback, and an end-to-end 31-LED variegated check. 285 tests.

## 0.5.5
- Fix: **zone names survive applies** — `plan_static_colors` and `plan_variegated_colors` now re-assert the saved layout's segment names (`"n"`, e.g. "Garage Front 1", "Lower Apex") whenever they write segment geometry or segment updates, so WLED's UI shows the zones labelled again after a layout drift/restore or reboot left them blank. Names are only sent when the zone actually has one, and the five 1-LED apex zones were confirmed intact (they are part of the saved layout, not junk).
- Tests: 4 new tests (names carried into static payloads and variegated prepares; omitted when the segment has none) and one prepare-shape expectation updated. 280 tests.

## 0.5.4
- Change: **the main paints immediately; secondaries follow** — the pre-apply endpoint wait now only covers the main WLED host and bridge-driven light entities. Each secondary mirror host gets its own bounded wait (`_wait_for_mirror_host`) inside `_mirror`, so a slow-booting secondary only delays its own mirror, never the main's look. A secondary still down at the deadline is skipped with a warning and recovered later by the reachability poll.
- Add: **configurable endpoint wait timeout** — new `endpoint_wait_timeout` option (10–300 s, default 90) in the options flow.
- Fix: **freshly-booted hosts are settled before painting** — a WLED that just power-cycled can answer HTTP with 200 before its LED output is ready (observed: per-LED colors accepted but never shown, strip stayed dark). Both the main wait and the per-mirror wait now require a host whose uptime is past 30 s (or one settle cycle confirming it stayed up) before POSTing colors.
- Tests: 4 new tests — main-wait ignores secondaries, configured timeout honored, per-mirror wait (immediate live, wait-then-succeed, deadline skip). 276 tests.

## 0.5.3
- Fix: **copy mirrors now show the main's whole look** — a multi-segment main (static/variegated partition the strip into many solid runs) is replicated per-LED onto copy hosts by sampling the main's colors proportionally onto their LED count (`replicate_main_look`); previously only the main's first segment was mirrored, so 2-segment+ looks lost all their colors on secondaries.
- Fix: **copy hosts recover after a reboot** — the last mirrored payload is stored for copy hosts too (previously only per-LED hosts), and the reachability poll now covers both copy and per-LED hosts, re-sending the stored look when a host's uptime drops or it comes back after being unreachable.
- Fix: **palette auto-sync actually works now** — the `/upload` POST was missing the required `path` form field, so WLED never stored the palette file at `/paletteN.json` and custom palettes never appeared on secondaries.
- Add: **bounded endpoint wait before each apply** — after the switch entities turn on, `_apply` polls the WLED hosts and bridge-driven light entities (freshly powered controllers can take tens of seconds to boot) for up to 90 s (5 s interval, 4 s HTTP timeout). If the main WLED is still down at the deadline the apply is skipped (reported as `skipped: main offline`); if only secondaries are down, a warning is logged and the apply continues.
- Tests: 15 new tests — look replication (projection, gap hold, RGB trim, empty fallback), single-segment classic mirror, copy-host reboot recovery; endpoint wait (live wait, timeout, main-offline skip, secondary-only warn, unavailable-entity filtering). 272 tests.

## 0.5.2
- Fix: `wled_effect_no_segments` mode now actually applies the chosen effect — the payload sends the effect's numeric index as `seg.fx` (WLED ignores a top-level `"effect"` string key; the old payload painted solid white), with nested `col` arrays.
- Fix: `wled_effect_no_segments` mode now uses the configured **favorite effects**: picks a random favorite that exists on the device, falling back to the full effect list when none are configured or none match.
- Fix: options flow no longer wipes conditionally-rendered fields (entity selectors, per-season effect/scene picks) when discovery comes up empty at render time; `mirror_hosts` / `per_led_hosts` are only cleared when their field was actually rendered, not when WLED discovery failed.
- Fix: multi-select `look_mode` comparison in the options flow — the per-LED override for `season_palette` now fires (it compared a list to a string, so it never did).
- Fix: season color palettes can be cleared again (emptying a season's color multi-select previously kept the old palette).
- Fix: auto-discovery works in the Govee / Twinkly / Hue bridges — `target_entities()` tested key membership against options merged over defaults (always true), so the auto toggle never discovered anything; an explicit non-empty selection still wins.
- Fix: one unavailable Govee / Twinkly light no longer aborts the remaining lights — each `turn_on` call is individually error-handled (Hue already was).
- Fix: Hue auto-discovery toggle no longer disables configured scenes/effects entirely; it only controls discovery (matching the other bridges).
- Add: custom palette scan on the main controller re-runs every 10 minutes instead of once per HA start, so palettes added or removed later are picked up (deleted palettes now disappear too).
- Fix: `extract_app_version()` anchors to a version keyword or quoted string and rejects year-shaped triples, so a copyright date in the served HTML can't select the wrong library tag.
- Tests: new coverage for the favorite-effect planner (fx index mapping, fallbacks, payload shape) and version extraction; 257 tests.

## 0.5.1
- Fix: `plan_season_palette()` now receives the holiday's actual color pool (the scheduler passed a season-keyed dict looked up by palette name, which always missed) — closeness scoring works again and segment `col` uses real pool colors instead of white ×3.
- Fix: season-palette shuffle-bag rebuild no longer crashes (`scored[indices[0]][0]` → `["name"]`); `season_palette` mode previously threw on every rebuild.
- Fix: multi-select look modes (and legacy "mix") now rotate through the selected sub-modes via a shuffle bag (`_plan_mode` dispatcher + `_next_mix_mode`) — `random` plans a library look and `season_palette` runs the season-palette planner instead of darkening the strip.
- Fix: single `_persist_state()` writer for the Store, so per-LED recovery payloads and shuffle bags no longer overwrite each other's keys in `.storage`; mix bag key persisted and restored.
- Fix: `season_palette_score()` returns the documented `-999999` for unresolvable palettes (`palette_stops_or_none()`); `stops_for()` keeps its fallback for other callers.
- Add: `start_schedule` / `stop_schedule` / `stop_schedule_and_turn_off` services registered in `services.yaml` (UI descriptions were missing).
- Cleanup: removed dead code (`_score_season_palette`, `_three_distinct_pool_colors`, `_resolve_palette`, stray imports); tests updated to current APIs — 254 tests green, CI green.

## 0.5.0
- Add: `season_palette` look mode fully implemented — `season_palette_score()` ranks palettes by closeness/coverage/festive rules, shuffle bag (no repeats until pool used up; first of new bag differs from last) persisted per season in `.storage`, `plan_season_palette()` writes `fx: 34`, `pal`, `col` (3 distinct pool colors), `frz: false`, `tt: 0` per segment with `pal: 0` fallback.
- Add: `season_palette_speed` (0–255) and `season_palette_intensity` / "Intensity / Saturation" (0–255) number entities, default 128.
- Fix: `mirror_payload()` `sx`/`ix` no longer coerce `0` to `128` (was `segment.get("sx") or 128`).
- Fix: per-LED hosts treated as copy hosts in `season_palette` mode; recovery payload generalized for copy payload re-send.
- Rework: mix mode chooses sub-mode first, calls only that planner; mix pool is LOOK_MODES without "mix"; persisted mode bag no immediate repeat; sub-mode reported in summary.
- Wire `season_palette` branch into `_apply` so mode no longer falls through to random.
- Strings: per-LED help text now says "ignored in season_palette mode"; added speed/intensity labels.
- Release housekeeping: `manifest.json` version bumped to 0.5.0; changelog entry added.

- Fix: WLED turn-off POSTs now run in parallel via `asyncio.gather`, so an unreachable host (e.g. .217 with its switch off) no longer delays turning off the others.
- Fix: turn-off WLED POSTs now check response codes via `raise_for_status()`, so a non-2xx reply surfaces as a warning instead of being silently ignored.
- Add: mix sub-modes now rotate through a shuffle bag (`season_palette`, `static`, `variegated`, `off`) — every sub-mode is used once per cycle without repeating until all have been used, persisted across applies via `mix_bag` in options data.
- Add: `_rotate_mix_bag()` static method on `HolidayLightScheduler` for unit-testable bag rotation/refill/shuffle.
- Add: stdlib `unittest` tests for `plan_season_palette()` (9 tests) and the mix shuffle bag (5 tests), runnable without Home Assistant.
- Test: `test_async_stop_and_turn_off_turns_switches_off` now gives its `FakeResp` a `raise_for_status()` method to match production behavior.

## 0.4.9
- Fix: `Apply look now` after the cutoff no longer turns everything off. `async_apply_now()` now calls `_schedule_next(end_of_show=False)` so it merely reschedules the next sunset; `_schedule_next()` gained an `end_of_show` flag (default `True`) so the scheduled chain still turns off at cutoff.

## 0.4.8
- Fix: `Stop schedule and turn off` now reaches all WLED hosts, not just the main host — parenthesized the conditional expression in `_async_turn_off_everything()` so `mirror_hosts` and `per_led_hosts` are included in the POST target list.
- Fix: `mirror_hosts` and `per_led_hosts` now reliably persist across options-flow saves (removed `conditional_keys.add()` skips).

## 0.4.7
- `Stop schedule and turn off` also powers down the main WLED host.

## 0.4.6
- Add: `Stop schedule and turn off` button — stops the schedule and POSTs `{"on": false}` to all WLED / Hue / Twinkly / Govee hosts plus switch entities.

## 0.4.5
- `Stop schedule` now leaves lights on (stops the schedule only); added separate `Stop schedule and turn off` button to power everything down.

## 0.4.4
- Add tests for `_parse_cutoff_time()` (HH:MM, HH:MM:SS, time object, bad-value fallback) — previously untested.
- `_parse_cutoff_time()` now falls back to a default (23:00) instead of raising on malformed input, so a bad `cutoff_time` can't break scheduling.
## 0.4.3
- Fix: config flow 500 error ("Config flow could not be loaded: 500 Internal Server Error") — v0.4.2's `vol.All(cv.time, ...)` wrapper still 500s because HA's form builder serializes the schema validator output itself. Replaced `cv.time` with `selector.TimeSelector()` (native HA time picker, serializes as `"HH:MM:SS"` string). Added `_parse_cutoff_time()` helper in scheduler.py accepting both `"HH:MM"` (legacy) and `"HH:MM:SS"` (TimeSelector) formats, used by `_past_cutoff()` and `_in_show_window()`.
## 0.4.2
- Fix: config flow 500 error (superseded by v0.4.3 — `vol.All(cv.time, ...)` still 500s; replaced with `selector.TimeSelector()` in v0.4.3).
## 0.4.1
- Fix: `_past_cutoff()` now handles cutoffs after midnight (e.g. 01:00) — previously `now.time() >= cutoff` skipped every look from cutoff onward, including evening looks at 23:00+ and morning looks when cutoff < morning start. `_schedule_next()` and `_apply()` use `_past_cutoff()` instead of raw time comparison.
- Fix: `_apply(..., morning_window=True)` now bypasses the cutoff check, so morning scheduled looks run even when the clock time is past the cutoff.
- Fix: per-LED recovery poll now runs during the morning window too (`_morning_window_active()` added; `_poll_per_led_reachability()` checks both `_in_show_window()` and `_morning_window_active()`), so a power cut during the morning triggers repost before the next apply.
- Fix: `_set_switches(False)` moved from `async_stop()` to `async_set_enabled(False)`. Stop/Unload/reload no longer turn switches off mid-show; switches stay as-is until the next apply. Turning the schedule off still switches them off.
- Fix: orphaned `cutoff_hour`/`cutoff_minute` number entities — HA keeps them in the entity registry as unavailable after reload; delete them manually under Settings → Devices & Services → Entities, and update any automation/dashboard referencing them to `switch_entities`/`cutoff_time`.
## 0.4.0
- Add: new `switch_entities` option (multi-select over `switch.*` entities). Switches turn on at the start of every scheduled look (evening and morning windows) and off at cutoff, sunrise, and Stop/Unload, via `homeassistant.turn_on`/`turn_off` with per-entity warning on failure.
- Add: new independent morning window. `morning_enabled` (bool) + `morning_minutes_before_sunrise` (int, default 30) schedules a window starting at sunrise minus the offset, running interval looks until sunrise, then switching off and rescheduling for tomorrow.
- Change: `cutoff_time` (`cv.time` time picker, stored as `"HH:MM"`) replaces the `cutoff_hour`/`cutoff_minute` number sliders; legacy hour/minute options are migrated on load and the number entities are removed.
## 0.3.72
- Fix: `hass.config_entries.async_update_entry` is no longer awaited — HA's entry update is synchronous (returns bool); awaiting it raised `TypeError: object bool can't be used in 'await' expression` and blocked setup for any entry still on `festive_only`.
- Fix: `scheduler._mirror_per_led` guards `Store.async_save` with `getattr(..., None)` so tests constructing the scheduler via `__new__` (bypassing `__init__`) don't break on the missing `_store` attribute; production always sets `_store` in `__init__`.
- Test: `test_debounce.py` now stubs `homeassistant.helpers.storage.Store` and `aiohttp` so all 46 debounce tests import and run (previously 0 ran).
## 0.3.71
- Fix: removed `await` from `hass.config_entries.async_update_entry` in `async_setup_entry` — it's a synchronous HA call returning a bool, so awaiting it raised `TypeError: object bool can't be used in 'await' expression` and blocked setup for any entry still on `festive_only`.
- Add `homeassistant.helpers.storage.Store` stub to `test_debounce.py` so the suite imports after `scheduler.py` began using `Store` for per-LED payload persistence.
- Release housekeeping: `manifest.json` version bumped to 0.3.71; changelog entry added.
## 0.3.70
- Fix release: `manifest.json` version bumped to 0.3.70 (was 0.3.68). `test_falls_back_to_normal_palette` in `test_plan_variegated_colors.py` now passes `festive_mix: False` since Christmas defaults to festive mix on.
- Migration: a saved `festive_only="off"` is honored after the `festive_only` → `festive_mix` rename (checked in `ensure_festive_mix()` and `plan_look()`), so turning it off isn't silently reverted to on.
- New direct unit tests for `ensure_festive_mix`, `festive_kinds`, `festive_only_looks`, and olive `[128, 128, 0]` classification in `tests/test_plan_static_colors.py`.

## 0.3.68
- Restored `lime` in `COLOR_NAMES` (`[0, 255, 0]`): the Easter (`pink`, `yellow`, `purple`, `lime`) and St. Patrick's (`green`, `lime`) default palettes reference `lime`, but it was missing from the compiler's color table, so it fell back to white. `lime` resolves to the same RGB as `green`; the dedup in `plan_variegated_colors` already collapses same-RGB names into one unique color, so the palette pool isn't enlarged.

## 0.3.67
- Removed duplicate RGB color names from `COLOR_NAMES` (`lime`→green, `aqua`→cyan, `fuchsia`→magenta): each name resolved to an identical RGB, so checking both members of a pair collapsed the palette pool and caused colors to repeat sooner than expected. The multi-select dropdown now offers each unique color exactly once.

## 0.3.66
- Fix "Stop schedule" not stopping. Each "Apply look now" scheduled the next look without cancelling the previous timer, so presses piled up timers and Stop cancelled only the newest; the rest still fired (and a fired timer didn't check whether the schedule was stopped). Now every reschedule cancels the pending timer first, scheduled looks are skipped while stopped, and starting twice can't duplicate the look or poll timers.
- Stop/Start is now remembered across Home Assistant restarts and integration reloads: the buttons, the "Scheduler enabled" switch and the start/stop services save it in the options (without reloading), and setup only starts the schedule when it's enabled.
- Fix the "Allow warm Christmas looks" switch, which awaited a non-awaitable Home Assistant call.
## 0.3.65
- New option: start time as minutes from sunset (-120 to +120, default 0). Negative starts before sunset (e.g. -20 = 20 minutes early), positive after. The first look fires at sunset + offset, and the per-LED recovery window opens at the same time.
## 0.3.64
- Fix variegated (and per-LED) going black after any animated look (random/adapt/exact, or mix landing on one). Reproduced live on WLED 16.0.1: switching a segment's effect to Solid, or changing its range, in the same request as the per-LED `i` colors makes WLED reset the segment on its next frame, wiping the colors; the segment is frozen by `i`, so it stays black until the next look. Variegated and per-LED now send a prepare request first (Solid, saved layout, leftover segments removed), wait 100 ms, then send the colors alone. Verified on the main after adapt, exact, static and variegated looks (339/339 bulbs correct in every frame) and on .217 after an animated effect (5/5; the old request gave 0/5).
- Per-LED recovery reposts send the stored prepare request before the colors, since a rebooted secondary may have a different effect or range.
## 0.3.63
- Fix the main going black in mix mode, both paths reproduced on WLED 16.0.1:
  - Exact looks now send `frz: false` on every segment. A previous static/variegated apply leaves segments frozen (WLED freezes on a per-LED `i` array), and the exact look's effects stayed frozen.
  - Variegated now sends each saved segment's `start`/`stop` (plus `grp`/`spc`) with its first chunk and removes leftover live segments. After an exact look collapsed WLED to one segment, the `i` array painted 6 of 339 LEDs and WLED blanked the rest.
- Fix the per-LED flash on secondaries (measured with WLED live view: ~300 ms solid-color frame between old and new colors). Removed the pre- and post-mirror unfreeze POSTs; per-LED and variegated payloads no longer send `frz: false` (WLED's freeze on `i` is what holds the colors) and send `tt: 0`. One POST per per-LED host per apply.
- `_mirror` no longer re-sends stale stored colors to a host that was unreachable before writing fresh ones.
- Per-LED mirror now applies the festive mix for Christmas (guarantees at least 2 festive kinds on the strip), shared with static and variegated via `ensure_festive_mix()`.
- Per-LED recovery repost now checks WLED's HTTP status and closes the response: a 4xx/5xx is logged as a warning and returns False instead of "Recovered per-LED colors". If a poll's repost fails, the host stays marked for recovery and the next poll retries it.
- Options labels for the WLED host checkboxes no longer say "comma-separated".
- Per-LED reachability poll only reposts between sunset and the cutoff, so a restart during the day or overnight no longer turns the secondary on. Restarts outside that window are recorded as handled; the sunset apply sends fresh colors.
- The poll no longer races an apply: it skips its repost while an apply is running and holds the apply lock while reposting, so stale colors can't land after new ones. A per-LED apply also records the host as current, so the next poll doesn't repost.
## 0.3.62
- Reachability poll timer for per-LED secondaries: polls each per-LED host's `/json/info` every 60 seconds, tracking reachable → unreachable → reachable transitions and uptime drops. Catches overnight smart-plug power cycles that happen between applies (when the host was off for the entire apply window). Re-sends the last stored per-LED colors immediately when a host comes back, so the secondary isn't left dark until the next scheduled apply.
- `_mirror` no longer skips the fresh per-LED mirror after a recovery repost: the host gets the new colors on the same apply instead of stale colors until the next apply.
- "Recovered per-LED colors after power loss" debug log now only prints when the repost actually succeeds; failures are logged at DEBUG level.
- Timer tests: unreachable→reachable, uptime drop (power cycle), repost failure returns False, stable host no repost.
## 0.3.61
- Restart recovery for per-LED secondaries: tracks each host's reachability; when a per-LED host regains power/connectivity after a smart-plug power cut (e.g. turned off at night), the last per-LED colors are re-sent immediately so the secondary isn't left dark until the next scheduled apply. Stores the last applied per-LED payload per host after every successful mirror POST.
- Optional per-LED debug log: one line per per-LED apply listing the host, LED count, and hex colors (logged at DEBUG level). Enables easy future comparison with Peek output.

## 0.3.60
- Per-LED mirror (`_mirror_per_led`, runs for per-LED hosts in any look mode) now deals colors from a shuffled, deduplicated palette round-robin: each color is used at most once before any repeat, repeats only happen when LEDs outnumber available colors, and adjacent LEDs are guaranteed different colors. Previously picked purely random colors per LED, so same-colored LEDs could touch and colors could repeat unnecessarily.
## 0.3.59
- Per-LED variegated colors now deal from a shuffled palette round-robin: each color is used at most once before any repeat, and repeats only happen when LEDs outnumber available colors. Adjacent LEDs are guaranteed different colors (colors never touch), so no two same-colored LEDs sit side by side.
## 0.3.58
- Fix WLED secondary controllers still freezing (frz:true) after "Apply look now" on v0.3.57: the post-mirror unfreeze fired immediately after the mirror POST while WLED was still processing it, so the unfreeze was lost. Added a 0.2s delay before the post-mirror unfreeze in both copy mode and per-LED mode, giving WLED time to apply its auto-freeze before the unfreeze resends the full segment config with frz:false.
## 0.3.57
- Fix WLED secondary controllers freezing on "Apply look now": WLED auto-sets frz:true whenever fx changes, overriding frz:false sent in the same mirror payload. Added a post-mirror unfreeze that resends the full segment config (including per-LED "i" colors and segment col/on/fx) after WLED's auto-freeze has taken effect, so frz:false is honored and per-LED colors are preserved. Applies to both copy mode and per-LED mirror mode.
## 0.3.56
- Fix CI test failures: `plan_static_colors()` and `plan_variegated_colors()` test calls were missing the required `settings` first argument, causing 34 TypeError errors on every test run. Added `None` as the `settings` parameter to all call sites in test_compiler.py, test_plan_static_colors.py, and test_plan_variegated_colors.py.
## 0.3.55
- Remove post-mirror unfreeze: sending `{"seg": [{"id": 0, "frz": false}]}` after a per-LED mirror POST caused WLED to drop the per-LED `i` array and collapse segment 0 back to a single solid color. The mirror payloads already set `frz: false` in the same request, so WLED won't auto-freeze on fx change, and the per-LED colors are preserved. Same removal applied to copy mode.
## 0.3.54
- Fix per-LED mirror showing all lights the same color: the post-mirror unfreeze was sending a segment update (`id`, `frz`, `on`) without the per-LED `i` array, which WLED interpreted as resetting segment 0's colors back to solid. Now sends only `{"seg": [{"id": 0, "frz": false}]}` so frz is cleared without touching `i`, `col`, or `fx`. Same minimal fix applied to the copy-mode post-mirror unfreeze.
## 0.3.53
- Post-mirror unfreeze: after each mirror POST (copy and per-LED modes), send a follow-up `frz:false` so WLED's auto-freeze-on-fx-change doesn't leave the secondary stuck black despite `on:true`.
## 0.3.52
## Fix: explicitly unfreeze secondary before mirroring

WLED auto-freezes segments on preset/palette changes, which can leave the
secondary stuck on black after the first Apply look now following a manual
preset press. The mirror payload already sets frz:false, but WLED can still
hold the freeze.

This release sends an explicit unfreeze
({"seg": [{"id": 0, "frz": false, "on": true}]}) to each secondary host
ahead of the mirror payload, with a brief settle delay, so the secondary
lights up on the first apply.

## What to do

In TrueNAS, edit the Custom App, change the tag to v0.3.52, and Save to redeploy.
## 0.3.51
## Feature: static mode keeps adjacent segments different colors

plan_static_colors() now orders segments by strip position and picks each
segment's color from the palette so it differs from the previous segment's
color. This prevents two adjacent same-colored segments from visually
merging into one big block of color.

If the palette has only one distinct color, adjacent segments can't be
differentiated, so that color is used for all segments.

## What to do

In TrueNAS, edit the Custom App, change the tag to v0.3.51, and Save to redeploy.
## 0.3.50
## Fix: first apply after preset no longer goes dark

The mirror read the main controller's state immediately after POSTing the
look, so WLED hadn't applied yet. The mirror copied the stale black/frozen
state to the secondary: first apply after a preset change went dark, second
apply succeeded.

Add a 0.5s pause before mirroring so WLED applies the look first.

## What to do

In TrueNAS, edit the Custom App, change the tag to v0.3.50, and Save to redeploy.
## 0.3.49
## Fix: secondary stays lit after preset changes

mirror_payload() and _mirror_per_led() posted segment updates to secondary
controllers without frz, so WLED auto-set frz:true when fx changed and froze
the strip on a black frame after pressing a WLED preset then Apply look now.

Add "frz": False to both mirror paths, matching the fix already in
build_look, plan_static_colors, and plan_variegated_colors.

## What to do

In TrueNAS, edit the Custom App, change the tag to v0.3.49, and Save to redeploy.
## 0.3.48
fix: restore saved segments before static/variegated compiles

plan_static_colors and plan_variegated_colors used the live snapshot
directly without calling ensure_saved_layout, unlike plan_look. When
WLED's layout drifted (e.g. a preset collapsed segments to one),
static/variegated only saw one segment and only updated one — leaving
the rest of the house at their previous color or dark.

Add settings param and ensure_saved_layout(settings, snapshot,
dry_run=True) to both, so all segments are restored before each gets
its own random static color.
## 0.3.47
fix: prevent WLED auto-freeze (frz) blacking out strips

WLED sets frz:true on a segment when fx changes (e.g. to Solid 0), freezing it on the previous effect's last frame — which can be black. The integration never sent frz, so WLED decided for itself. Mix/adapt applies left the secondary strip dark even though WLED reported on+bri.

Add "frz": False to every segment update in build_look, plan_static_colors, and plan_variegated_colors so the integration explicitly controls freeze state instead of letting WLED auto-freeze on a black frame.
## 0.3.46
Fix v0.3.39 palettes regression: WLED /json/palettes returns a list, not a dict. Restored the list check so mix/adapt/exact applies no longer raise 'None of the curated palettes are installed on this controller.' Includes regression tests.
## 0.3.45
## v0.3.45

### Palette sync test fixes

- Initialize _palette_sync_in_progress in PaletteSyncFailureTests setUp
  (tests build the scheduler via __new__, bypassing __init__)
- Add test_overlap_guard_skips_concurrent_sync covering the in-progress flag

All 16 tests in tests/test_debounce.py pass.
## 0.3.44
## v0.3.44

### Palette sync hardening

- Use hass.async_create_background_task for palette sync so the task
  is strongly referenced and not garbage-collected mid-run
- Add _palette_sync_in_progress flag to prevent overlapping syncs

### Carried from v0.3.43

- _palette_hash only advances when every copy host succeeds, so an
  offline/skipped host is retried on the next cycle even if main
  palettes have not changed
- Reset a host's consecutive failure count after a 10-minute
  cooldown so a twice-failed host is not skipped until HA restarts
- Docstring: sync palettes "to" secondary controllers

Note: .217 is a per-LED host and is excluded from palette sync; these
changes matter if you add a copy-mode secondary later.
## 0.3.42
Palette sync fixes for the 30-second apply problem:
- Skip palette sync for per-LED hosts and when no copy-mode hosts exist
- Throttle palette sync to once per 5 minutes; skip when main palette hash is unchanged
- 3s timeouts; give up on a host after 2 consecutive failures
- Fire look_applied event before mirror so bridges do not block on slow sync
- Hue/Twinkly bridge debounce (2s) to prevent rapid double applies
- All 132 tests pass
## 0.3.41
Apply lock + debounce to Govee, Hue, Twinkly bridges; scheduler debounce; host dedupe tests
## 0.3.40
## 0.3.40

- Fix Hue bridge crash on every apply: `normalise_entities` was used but never imported (NameError at hue_bridge.py line 38). Hue now changes again.
- Govee, Hue, and Twinkly no longer return early on `static_colors` (WLED-only). All three now pick a seasonal scene in static and variegated modes instead of silently skipping — Govee was changed on only 3 of 14 applies before this.
- Serialize concurrent look applies with an `asyncio.Lock` so two applies firing close together (e.g. 0.1s apart) don't drop Govee scenes.
- `normalise_hosts` dedupes by host: when the same host appears as both a copy host and a per-LED host, `per_led` wins instead of mirroring twice.
## 0.3.39
## What is changed

Static colors and variegated colors modes now respect the Festive mix toggle — Christmas output is guaranteed to show at least 2 festive kinds (red/green/white) when festive_mix is on (default on), and honors it when turned off. Applies to random/static/variegated/mix look application modes.

## Full changelog

https://github.com/cmgj74/holiday-light-scheduler-sync/compare/v0.3.38...v0.3.39
## 0.3.38
## v0.3.38

- Variegated colors: WLED's "i" array indexes relative to each segment's own start, so subtract the segment's absolute start offset. Segments starting above LED 0 (e.g. Eaveglow zones fascia/peaks) now color correctly instead of shifting into the wrong LEDs. A chunk split mid-segment also keeps its relative start right.
- Per-LED mirror: each chunk now sends start/stop so WLED knows which LEDs the "i" array addresses, instead of falling back to segment 0's existing (possibly shorter) range. i[0] is relative to segment start (0).
- Chunk size raised 300 -> 1000 (~9 KB, still under WLED's ~16 KB cap), so a 339-LED strip applies in one POST instead of two.

Full changelog: https://github.com/cmgj74/holiday-light-scheduler-sync/blob/main/CHANGELOG.md
## 0.3.37
## What changed

**Variegated colors fix** — one WLED segment per original segment using the per-LED `i` array ([start, "RRGGBB", ...], fx 0) instead of one sub-segment per LED, keeping POST bodies small enough to avoid WLED's 413 "payload too large" error on large strips.

**Chunking** — large strips are split across multiple payloads so any single segment over 300 LEDs is divided into POST bodies under WLED's ~16 KB limit.

### Full changelog
- Variegated colors: one WLED segment per original segment using the per-LED `i` array ([start, "RRGGBB", ...], fx 0) instead of one sub-segment per LED, keeping POST bodies small enough to avoid WLED's 413 "payload too large" error on large strips
- Chunk large strips across multiple payloads so any single segment over 300 LEDs is split into POST bodies under WLED's ~16 KB limit
## 0.3.36
special-date looks no longer fall to white; unknown-color warning via HA logger

active_holiday now returns a matched special date even when its looks list is empty, so special-date looks no longer fall through to seasons → normal/white.

The unknown static color name warning now uses the HA logger (_LOGGER.warning) instead of printing to stderr (compiler.py runs under shell_command where stderr is lost).
## 0.3.35
Deep-merge saved config-entry palettes with defaults. _options() shallow-merged entry options, so a saved CONF_STATIC_COLORS_PAL replaced the default dict entirely and pre-existing installs missed the new holidays (falling back to normal/white). Now deep-merges the palettes dict: saved values win for edited holidays, new defaults fill in the rest.
## 0.3.34
Fix KeyError: 'looks' when autopilot is enabled. scheduler._apply now passes holidays grouped with their looks (via holidays_from_library) to active_holiday instead of raw library rules. Adds regression tests.
## 0.3.33
Per-LED mirror now uses the active holiday season instead of defaulting to normal. Add static color palettes for diwali, hanukkah, mardi_gras, memorial_day, new_year, pride, cinco_de_mayo. Adds tests.
## 0.3.32
Static colors resolve palettes to RGB (static/variegated/per-LED mirror); warn on unknown color names falling back to white. Pass active holiday/season through coordinator data; holidays without a palette fall back to normal then white. Add easter/st_patricks/july_4th palettes. Festive filter now requires red+green. Adds tests.
## 0.3.31
Fix static colors showing white instead of configured colors.\n\n- resolve_color() + _COLOR_NAMES map in compiler.py converts color-name palette strings ("red", "green", etc.) to RGB triplets before use in plan_static_colors, plan_variegated_colors, and scheduler._mirror_per_led.\n- config_flow.py now normalizes CONF_STATIC_COLORS_PAL defaults (color names) to RGB triplets before saving.\n- plan_variegated_colors per-segment bri already matched static mode (payload-level bri from snapshot state).\n\nAll 59 tests pass.
## 0.3.30
## v0.3.30 — Fix brightness sync

- `plan_static_colors` / `plan_variegated_colors` now preserve main's current brightness instead of hard-coding `bri: 255`, so main no longer jumps to 100% on every apply.
- `_mirror_per_led` now respects the "Mirror brightness" toggle: when on, posts main's brightness to per-LED secondaries; when off, leaves the secondary's brightness untouched.
- Tests updated to assert brightness is carried from the snapshot instead of asserted as 255.

Manifest bumped 0.3.29 -> 0.3.30.
## 0.3.27
- Add **Mirror brightness to secondary WLED hosts** toggle (on by default): copy-mode mirroring sends `bri` from the main controller only when the toggle is on. Turn it off to keep each secondary's brightness independent — on/off, segments, effect, and palette still mirror. With the toggle off the state payload omits `bri` entirely instead of sending `null`.
- Completes the `mirror_brightness` option groundwork from v0.3.26 (const, defaults, and `mirror_payload(include_brightness=)`); 92 unit tests pass.
## 0.3.26
## Holiday Light Scheduler & Sync v0.3.26

- Fix: config flow and coordinator no longer fail when `/eaveglow.json` is intermittently unavailable — it is now non-fatal; only `/json` is required to connect/poll

Install via HACS/Marketplace or copy `custom_components/holiday_light_scheduler_sync` into your HA config and restart.
## 0.3.25
- Test release to verify GitHub/HACS release indexing
## 0.3.24
Add Hue scenes support per season\r\n\r\n- New hue_scenes.py helper: season-to-Hue-scene mapping with normal fallback\r\n- HueBridge applies configured Hue scene (scene.turn_on) before falling back to Hue effect for each season\r\n- Config flow: per-season Hue scene multi-select dropdowns from discovered Hue scenes\r\n- Labels in strings.json and translations/en.json\r\n- Tests: test_hue_scenes.py (7 tests)
## 0.3.23
Mirror hosts: split into two UI fields — "Secondary WLED hosts (copy mode)" and "Per-LED WLED hosts (comma-separated)". Plain host names mirror the main's look; per-LED hosts give each LED its own color from the season's palette (replaces `host:per_led` suffix).
## 0.3.22
Mirror hosts: per-LED mode now configurable in the UI — enter `host:per_led` in the Mirror Hosts field to give each LED on a secondary WLED controller its own color from the season's palette (plain host name = copy mode, unchanged)
## 0.3.21
Fix: config flow options form 500 error — moved field description from `cv.multi_select()` to `vol.Optional()` where it belongs
## 0.3.20
Christmas default palette adds blue and silver (alongside red, green, gold, white, orange, purple)
## 0.3.19
Static color palette fields are now a color-name select list (dropdown) instead of free-text RGB triplets
- Default colors use color names (e.g. christmas: red;green;gold;white;orange;purple)
- 25 color names available: red, green, blue, white, black, yellow, cyan, magenta, orange, purple, pink, gold, silver, lime, teal, navy, maroon, olive, aqua, fuchsia, warm_white, cool_white, brown, sienna
- Existing RGB triplet palettes are converted to names on display where a match exists
## 0.3.18
Static color palette fields now accept color names (red, green, blue, gold, warm_white, etc.) in addition to RGB triplets (255,0,0;0,255,0;...)
- Per-season palette fields show inline description with examples
- Invalid palette entries are silently skipped instead of erroring
## 0.3.17
Make look mode labels self-descriptive: "Look selection mode — how looks are chosen from the library" and "Look application mode — how looks are applied to your lights"
- Expand per-field descriptions so each mode explains what it does (random/exact/adapted, random/static/variegated/mix)
## 0.3.16
Add variegated look application mode: mixed colors per LED across all lights on the WLED controller, drawn from the season's static color palette. Each LED gets its own 1-LED sub-segment with a random palette color.
- Look application mode options now: random, static, variegated, mix.
- Govee/Hue/Twinkly bridges skip variegated colors events (WLED-only), same as static colors.
## 0.3.15
Split look mode into two distinct settings: "Look selection mode" (random/exact/adapted — how looks are chosen from the library) and "Look application mode" (random/static/mix — how looks are applied), with descriptive tooltips on each
- Add per-field descriptions to integration options so each setting explains what it does
- Fix look_mode options field showing raw key name instead of "Look application mode"
## 0.3.14
Add look modes: random/static/mix — mix randomly chooses between random and static per look cycle
- Add static colors mode: WLED-only solid colors from per-season static color palettes (semicolon-separated RGB triplets). Govee/Hue/Twinkly bridges skip static colors events.
- Add per-LED mirror mode for secondary WLED hosts: reads target LED count via /json/info, sets each LED to a random static palette color via /json/state segments. Mirror hosts are dict entries {host, mode}; plain strings default to copy mode.
- Fix valentine -> valentines static palette key so Valentine's Day palette matches the season key used everywhere else.


## 0.3.13


- Fix Hue discovery so individual Hue lights (not just groups) are found. Changed platform match from exact `== "hue"` to case-insensitive substring `"hue" in platform`, matching the Govee discovery pattern.

## 0.3.12


- Add Hue lighting support alongside Twinkly and Govee. Hue lights are discovered from registered HA light entities, can be explicitly selected (auto-discovery only when no list configured), support per-season Hue effects, and have their own Hue auto toggle that follows the same pattern as Twinkly/Govee.

## 0.3.11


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
