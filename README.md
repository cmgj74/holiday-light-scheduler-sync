# Holiday Light Sync

Home Assistant custom integration for Eaveglow-driven WLED and Govee holiday lights.

## Status

Phase 5 complete: Marketplace/HACS-ready, documented and covered by a GitHub Actions test workflow. It runs side-by-side with the existing Eaveglow shell-command automation; see `docs/CUTOVER.md` before disabling that old automation.

## What this will do

- Read `/eaveglow.json` and `/eaveglow-library.json` from the Eaveglow controller.
- Read live WLED state and compile/apply looks in-process (Phase 2).
- Own the random-look schedule instead of a shell-command automation (Phase 3).
- Optionally drive a Govee cone tree with matching scenes/colors (Phase 4).

The controller serves data only. No Python is downloaded from or executed on the controller.

## Christmas colors

**Festive colors only (red/green/white Christmas)** is on by default. It limits
the Christmas rotation to red, green and white looks. Blue/white winter looks
are excluded. Turn it off in the integration options if you want green/gold,
warm amber, ice-blue and other winter looks in the rotation.

## Govee bridge

In the integration options, enable **Auto-discover Govee light entities** to include
all `light.*` entities registered by any Govee integration. Additional lights can
also be selected under **Additional Govee lights**; the legacy single-entity setting
is migrated automatically.

Reopen the options form after setting/changing Govee entities — the scene dropdowns
are populated from the combined `effect_list` of those entities, including DIY
scenes created in the Govee app.

Choose one or more scenes per season (Christmas, Halloween, etc.), or leave
**normal** as a fallback. HA rotates through the selected scenes in order on
each look application. When a look is applied, the integration calls
`light.turn_on` with the next `effect` on every selected/discovered light.
No Govee lights configured or discovered means the bridge is off.

## Install

### Home Assistant 2026.11 or newer (Marketplace)

HACS is built into Home Assistant as **Marketplace** starting with 2026.11.
Standalone HACS cannot be installed on these versions.

1. **Settings → Marketplace** (accept the one-time risk notice if shown)
2. Upper-right → **Add from link**
3. Under **GitHub link**, enter `https://github.com/cmgj74/holiday-light-sync`
4. Select **Add** — connect a GitHub account if prompted
5. Find **Holiday Light Sync** and select **Install**
6. The setup flow should open directly; restart HA only if it asks

### Home Assistant 2026.10 or older (HACS)

1. HACS → Integrations → ⋮ → Custom repositories
2. Add `https://github.com/cmgj74/holiday-light-sync` as **Integration**
3. Install **Holiday Light Sync**
4. Restart Home Assistant

### Manual install (any version)

Copy `custom_components/holiday_light_sync` from this repo into HA's
`config/custom_components/` and restart Home Assistant.

See [docs/CUTOVER.md](docs/CUTOVER.md) for configuration, verification and the
side-by-side cutover from the old shell-command automation.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q custom_components
```
