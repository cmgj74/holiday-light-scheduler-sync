# Holiday Light Scheduler & Sync

Home Assistant custom integration for Eaveglow-driven WLED and Govee holiday lights.

## Status

Current release: **v0.3.27**. Marketplace/HACS-ready, documented and covered by a GitHub Actions test workflow.

## What it does

- Read `/eaveglow.json` from the Eaveglow controller for layout and holiday calendar.
- Use the bundled look library snapshot by default in **auto** mode, which reads the controller's Eaveglow-Web version and fetches the matching GitHub tag's library when needed. Per-entry sources also allow bundled, controller-published or custom-URL libraries.
- Compile and apply looks in-process from live WLED state and Eaveglow data.
- Include the built-in scheduler: a look at sunset, then random rotations until a cutoff — no external automation needed.
- Optionally drive a Govee cone tree with matching scenes/colors.

The controller serves data only. No Python is downloaded from or executed on the controller.

## Scheduling

Holiday Light Scheduler & Sync is the look changer as well as the library/scene sync. With
**Scheduler enabled** (on by default), it applies a look at sunset, then picks a
new random look every **5–10 minutes** by default until the cutoff (23:00 by
default), leaving the WLED off timer in control after that. The interval, cutoff,
mode and their ranges are editable in the integration options. **Apply look now**
and **Apply look (dry run)** remain available manually at any time, including
after cutoff.

## Look modes

Three look modes are available in the integration options:

- **random** (default) — picks a random look from the library each cycle, exactly as before.
- **static** — applies solid static colors only (no effects) to the WLED controller. Each segment gets one color drawn from that season's static color palette.
- **variegated** — applies mixed static colors, one random palette color per LED across all lights on the controller. Each LED gets its own 1-LED sub-segment, creating a mixed/variegated look.
- **mix** — each look cycle randomly chooses between random and static.

Static colors mode is **WLED-only**: the Govee, Hue, and Twinkly bridges skip static colors events entirely, so static looks only affect WLED controllers and their mirrors.

## Static color palettes

Each season has its own static color palette, entered as semicolon-separated RGB triplets, e.g. `255,0,0;0,128,0;255,255,255`:

| Season | Default palette |
|--------|-----------------|
| Christmas | 255,0,0;0,128,0;212,175,55;255,255,255;255,140,0;128,0,128 |
| Halloween | 255,140,0;128,0,128;0,0,0;255,215,0 |
| Thanksgiving | 255,140,0;139,69,19;255,215,0;160,82,45 |
| Valentine's Day | 255,0,0;255,192,203;255,20,147;0,0,0 |
| Normal | 255,255,255;255,255,200;200,200,255 |

These palettes feed static colors mode and per-LED mirror mode.

## Secondary WLED controllers

Add extra WLED hosts under **Secondary WLED hosts** and tick each host you
want mirrored (checkboxes), e.g. `192.168.1.217` and `192.168.1.218`. Every
applied look is mirrored to every selected host.

Each mirror host runs in one of two modes:

- **copy** (default) — mirrors the main controller's full WLED state to the secondary.
- **per_led** — each LED on the secondary gets one random solid color from the season's static palette, set via individual WLED segments. The integration reads the target's LED count from `/json/info` and writes each LED via `/json/state`.

Mirror hosts default to copy mode; per_led is opt-in per host.

**Sync palettes to mirrored WLED hosts** is on by default. If a secondary has
the same custom palette file, the exact palette ID is copied. Otherwise the
palette is mapped to the closest built-in palette by color family.

**Mirror brightness to secondary WLED hosts** is on by default. With it on,
copy-mode mirroring sends `bri` from the main controller so secondaries follow
its brightness. Turn it off to keep each secondary's brightness independent —
on/off, segments, effect, and palette still mirror, only the brightness is
left alone.

**Auto-sync palette files to secondary WLED hosts** is on by default. On each
look cycle, the integration compares the main controller's 24 custom palette
files with each secondary and uploads only the changed ones via WLED's `/upload`
endpoint. Turn it off to stop copying palette files.

The `scripts/sync_wled_palettes.py` script remains available for a one-time
manual copy if needed:

```bash
python3 scripts/sync_wled_palettes.py --source 192.168.1.230 \
  --target 192.168.1.217 --target 192.168.1.218
```

## Hue bridge

In the integration options, enable **Auto-discover Hue light entities** to include
all `light.*` entities registered by the Hue integration. Additional lights can
also be selected under **Additional Hue lights**.

Choose one or more effects per season (Christmas, Halloween, etc.), or leave
**normal** as a fallback. On each look application the integration picks an
effect at random from the selected effects for that season — no effect repeats
until every effect in the season has been used, then the pool reshuffles.
HA calls `light.turn_on` with the chosen `effect` on every selected/discovered
Hue light. No Hue lights configured or discovered means the bridge is off.

Hue is skipped for static colors mode — static colors is WLED-only.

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
include all `light.* entities registered by the built-in Twinkly Lights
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

- Press **Apply look (dry run)** — the notification shows the season, mode,
  summary and which Govee scene / Twinkly effect would be selected (no lights change).
- Press **Apply look now** — WLED changes, and the chosen Govee scene fires if
  the bridge is set up.
- Check the status sensor: `library_source`, `library_version`, `controller_version` and `library_sha` confirm the active look library. After a real Apply, `last_summary`, `last_mode` and `last_season` are populated; a dry run does not set them.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q custom_components
```
