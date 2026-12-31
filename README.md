# Holiday Light Scheduler & Sync

Home Assistant custom integration for Eaveglow-driven WLED, Govee, Hue and
Twinkly holiday lights.

## Status

Current release: **v0.5.49**. Marketplace/HACS-ready, documented and covered by a test suite.

## What it does

- Read `/eaveglow.json` from the Eaveglow controller for layout and holiday calendar.
- Use the bundled look library snapshot by default in **auto** mode, which reads the controller's Eaveglow-Web version and fetches the matching GitHub tag's library when needed. Per-entry sources also allow bundled, controller-published or custom-URL libraries.
- Compile and apply looks in-process from live WLED state and Eaveglow data.
- Run the built-in scheduler: a look at sunset, a look in the morning window before sunrise (optional), then random rotations until the cutoff — no external automations needed.
- Mirror every look to secondary WLED controllers (whole-strip copy or per-LED color deals).
- Drive Hue, Govee and Twinkly lights with matching scenes, effects or holiday colors per season.

The controller serves data only. No Python is downloaded from or executed on the controller.

## Scheduling

With **Scheduler enabled** (on by default), the integration applies a look at
sunset, then picks a new look every **5–10 minutes** by default until the
cutoff (23:00 by default). A separate **morning schedule** can apply a look in
a window before sunrise (default: 30 minutes before). The morning window
always closes at sunrise with the full end-of-show turn-off (WLED hosts,
bridge lights, then the switch entities) — even after a restart mid-window or
a failed apply. At the cutoff, the
end-of-show routine turns the lights off and reschedules for the next sunset.

**Safety nets keep the windows honest.** A persisted show-active flag records
when a window is open: a restart during the evening show resumes the interval
chain so the cutoff turn-off still fires, and a restart with the flag set
outside every window turns the lights off. A 60-second health check re-arms a
dead timer chain mid-window (warning logged once per stale condition).

**Turn-off is verified, not assumed.** The end-of-show routine switches the
master power *and every lit segment* off on each WLED host (some WLED builds
keep individually-on segments lit behind a master off), then reads each host
back: anything still lit gets one re-sent off payload, and a host that stays
on is named in a warning. Bridge targets are resolved the same way the apply
path resolves them — explicit selection, falling back to auto-discovery — so
lights painted by a look are also switched off at end of show even when they
were never picked explicitly. Hue/Twinkly/Govee picks and the switch entities
are checked in HA's state registry — one retry, then a warning
listing whatever stayed on. Applies always switch the segments back on, so a
turn-off can never leave the next show dark, and brightness is left untouched
by the off payload (WLED keeps its value while off, so no 100% jumps). Applies
also power a host on before painting it: WLED 16 does not render per-LED
(`"i"`) colors from the same request that turns the strip on, so the power-on
is sent on its own and settled first (main, per-LED mirrors and recovery
reposts alike). The per-LED mirror checks the host's state first and skips
the power-on for hosts already lit.

**Apply look now** and **Apply look (dry run)** are available as button
entities at any time, including after cutoff. A manual apply also resumes the
automatic rotation.

## Apply look (dry run)

The dry-run button plans the **next** look without touching any lights and
reports:

- the active season and the selected look modes,
- which mode the rotation would draw next (without consuming it),
- the planned WLED summary (effect + palette),
- what each configured secondary (WLED mirror, per-LED host, Govee, Hue,
  Twinkly) would do at that apply.

Dry runs never consume the mode or palette rotations, so what they report is
exactly what the next real apply will use.

## Look modes

Look modes are multi-select in the integration options. With more than one
selected, each apply rotates through them (shuffle-bag: no repeats until all
have run).

- **random** — picks a look from the library each cycle, rebuilt as a recipe for your lights.
- **static** — solid static colors only (no effects); each segment gets one color from that season's palette.
- **variegated** — one random palette color per LED across the controller, as a mixed/variegated look.
- **season_palette** — runs WLED's per-segment palette (fx 34): each segment gets the season's holiday palette, chosen by scoring candidate palettes (built-in and your ★ custom palettes) against the season's color pool. Only palettes whose colors actually fit the pool — and, for Christmas, carry at least two festive kinds (red/green/white) — are rotated; the palette rotates each apply via a shuffle bag.
- **wled_effect_no_segments** — runs your **favorite WLED effects** (selected from the main's effect list) across all existing segments. Effects, palettes, speed and intensity follow the holiday: the holiday's scored palette rotates each apply, up to three pool colors are set as base colors, and one shared speed/intensity is rolled per apply from the configured min–max sliders. The main's current brightness is preserved.

Static and variegated modes are **WLED-only**: the Govee, Hue and Twinkly
bridges skip them, so those looks only affect WLED controllers and their mirrors.

## Speed and intensity sliders

Two min–max slider pairs in the options control how animated the looks run:
every apply rolls one speed and one intensity from the configured ranges and
applies them to the whole main controller (library looks, season palette and
favorite-effect modes).

## Static color palettes

Each season has its own static color palette, entered as semicolon-separated RGB triplets, e.g. `255,0,0;0,128,0;255,255,255`:

| Season | Default palette |
|--------|-----------------|
| Christmas | 255,0,0;0,128,0;212,175,55;255,255,255;255,140,0;128,0,128 |
| Halloween | 255,140,0;128,0,128;0,0,0;255,215,0 |
| Thanksgiving | 255,140,0;139,69,19;255,215,0;160,82,45 |
| Valentine's Day | 255,0,0;255,192,203;255,20,147;0,0,0 |
| Normal | 255,255,255;255,255,200;200,200,255 |

These palettes feed static colors mode, variegated mode, per-LED mirror mode and the favorite-effects holiday colors.

## Secondary WLED controllers

Add extra WLED hosts under **Secondary WLED hosts**. Every applied look is
mirrored to every configured host. Each host runs in one of two modes:

- **copy** (default) — mirrors the main controller's look. Solid multi-segment looks are replicated per-LED by sampling the main's colors proportionally; when the main runs one uniform animated effect (favorite WLED effect or season palette), the copy host runs that same effect instead, so the animation is preserved.
- **per_led** — each LED on the secondary gets its own color from the season's static palette via the shuffle-bag deal (distinct colors, no adjacent repeats). Per-LED hosts always follow the per-LED color rules; when the main is running an animated effect, a per-LED host follows that effect instead so the whole house animates together.

Per-LED mode wins if a host is listed in both. Offline hosts are skipped and
recovered automatically: the integration tracks each secondary's uptime and
re-sends its last look after a reboot.

**Sync palettes to mirrored WLED hosts** is on by default. Palettes are
resolved **per host**: if the secondary has the same custom palette file, its
exact local palette ID is used (the custom-palette ID base differs between
WLED versions — 16.x uses `200 − slot`, 0.15 uses `255 − slot` — and the
integration knows both). Otherwise the palette is mapped to the closest
built-in palette by color family.

**Mirror brightness to secondary WLED hosts** is on by default. With it on,
mirroring sends `bri` from the main controller so secondaries follow its
brightness. Turn it off to keep each secondary's brightness independent —
on/off, segments, effect, and palette still mirror, only the brightness is
left alone. The main controller's brightness is always left as you set it;
applies never force it to 100%.

**Auto-sync palette files to secondary WLED hosts** is on by default. On each
look cycle the integration compares the main controller's custom palette files
with each secondary (tracked per host, so a host added later or previously
offline is caught up) and uploads only the missing or changed ones via WLED's
`/upload` endpoint. Note WLED loads custom palette files at boot: a host
receiving palettes for the first time needs one power cycle before custom
palette IDs render. Turn the option off to stop copying palette files.

## Hue bridge

In the integration options, enable **Auto-discover Hue light entities** to
include all `light.*` entities registered by the Hue integration (groups and
zones are filtered out — actual lights only, shown as "Friendly Name
(entity_id)", sorted A–Z). Additional lights can also be selected under
**Additional Hue lights**.

For each season you can choose a **scene**, a **native effect**, or the special
**Holiday colors** pseudo-effect. Priority per apply: scene first, then
Holiday colors, then the native effect. **Holiday colors** deals one color per
bulb from the palette the current look actually chose (its gradient stops, so
the bulbs match the colors the strip is displaying; falls back to the season's
static palette) in entity-id order with festive mix rules, via `light.turn_on`
with `rgb_color` — it works on any Hue light, including ones that expose no
native effect list.

Options can also be changed without restarting Home Assistant via the
`holiday_light_scheduler_sync.update_options` service: pass an `options` map of
known option keys (e.g. `favorite_effects`, `hue_entities`, `speed_min`/`speed_max`)
and the entry updates and reloads immediately.

No Hue lights configured or discovered means the bridge is off.

## Govee bridge

In the integration options, enable **Auto-discover Govee light entities** to include
all `light.*` entities registered by any Govee integration. Additional lights can
also be selected under **Additional Govee lights**.

Reopen the options form after setting/changing Govee entities — the scene dropdowns
are populated from the combined `effect_list` of those entities, including DIY
scenes created in the Govee app.

Choose one or more scenes per season (Christmas, Halloween, etc.), or leave
**normal** as a fallback. On each look application the integration picks a
scene at random from the selected scenes for that season — no scene repeats
until every scene in the season has been used, then the pool reshuffles.
HA calls `light.turn_on` with the chosen `effect` on every selected/discovered
light. No Govee lights configured or discovered means the bridge is off.

## Twinkly bridge

In the integration options, enable **Auto-select Twinkly light entities** to
include all `light.*` entities registered by the built-in Twinkly Lights
integration. Additional lights can also be selected under **Additional Twinkly
lights**.

Reopen the options form after setting/changing Twinkly entities — the effect
dropdowns are populated from the combined `effect_list` of those entities
(movies/music/effects exposed by each Twinkly device).

Choose one or more effects per season (Christmas, Halloween, etc.), or leave
**normal** as a fallback. On each look application the integration picks an
effect at random from the selected effects for that season — no effect repeats
until every effect in the season has been used, then the pool reshuffles.
HA calls `light.turn_on` with the chosen `effect` on every selected/discovered
Twinkly light. No Twinkly lights configured or discovered means the bridge is
off.

## Look library source

- **auto** — default; reads the controller's Eaveglow-Web version and fetches that tag's `library.json` from GitHub when it differs from the bundled snapshot
- **bundled** — uses `library.json` shipped with the integration
- **controller** — fetches `/eaveglow-library.json` from the controller if you publish it
- **url** — fetches a JSON library from a custom URL

The status sensor shows `library_source`, `library_version`, `controller_version` and `library_sha` so you can confirm which snapshot is active.

GitHub fetches are cached per version for the life of the config entry. If GitHub is unreachable or the tag is missing, auto mode falls back to the bundled library.

## Christmas colors

**Festive colors only (red/green/white Christmas)** is on by default. It keeps
palettes that contain **red+green or red+white** — blue and other colors are
allowed as accents. Turn it off in the integration options if you want any
Christmas palette, including blue/white-only winter looks.

## Install

### Home Assistant 2026.11 or newer (Marketplace)

HACS is built into Home Assistant as **Marketplace** starting with 2026.11.
Standalone HACS cannot be installed on these versions.

1. **Settings → Marketplace** (accept the one-time risk notice if shown)
2. Upper-right → **Add from link**
3. Under **GitHub link**, enter `https://github.com/cmgj74/holiday-light-scheduler-sync`
4. Select **Add** — connect a GitHub account if prompted
5. Find **Holiday Light Scheduler & Sync** and select **Install**
6. The setup flow should open directly; restart HA only if it asks

### Home Assistant 2026.10 or older (HACS)

1. HACS → Integrations → ⋮ → Custom repositories
2. Add `https://github.com/cmgj74/holiday-light-scheduler-sync` as **Integration**
3. Install **Holiday Light Scheduler & Sync**
4. Restart Home Assistant

### Manual install (any version)

Copy `custom_components/holiday_light_scheduler_sync` from this repo into HA's
`config/custom_components/` and restart Home Assistant.

## Verify

- Press **Apply look (dry run)** — the notification shows the season, the
  planned mode and WLED summary, and what each secondary (WLED mirrors, Govee,
  Hue, Twinkly) would do. No lights change and no rotations are consumed.
- Press **Apply look now** — WLED changes and the configured secondary
  bridges fire; the automatic rotation resumes from there.
- Check the status sensor: `library_source`, `library_version`,
  `controller_version` and `library_sha` confirm the active look library.
  After a real Apply, `last_summary`, `last_mode` and `last_season` are
  populated; a dry run does not set them.

## Development

```bash
python3.9 -m pytest tests/ -q
python3 -m compileall -q custom_components
```
