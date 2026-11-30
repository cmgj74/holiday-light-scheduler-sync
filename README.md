# Holiday Light Sync

Home Assistant custom integration for Eaveglow-driven WLED and Govee holiday lights.

## Status

Phase 5 complete: HACS-ready, documented and covered by a GitHub Actions test workflow. It runs side-by-side with the existing Eaveglow shell-command automation; see `docs/CUTOVER.md` before disabling that old automation.

## What this will do

- Read `/eaveglow.json` and `/eaveglow-library.json` from the Eaveglow controller.
- Read live WLED state and compile/apply looks in-process (Phase 2).
- Own the random-look schedule instead of a shell-command automation (Phase 3).
- Optionally drive a Govee cone tree with matching scenes/colors (Phase 4).

The controller serves data only. No Python is downloaded from or executed on the controller.

## Govee bridge

In the integration options, set **Govee light entity** to your cone tree's `light.*` entity.
After it is set, reopen the options form — the scene dropdowns will be populated from that
entity's live `effect_list`, including DIY scenes created in the Govee app.

Choose a scene per season (Christmas, Halloween, etc.), or leave **normal** as a fallback.
When a look is applied, the integration calls `light.turn_on` with the matching `effect`.
No Govee entity configured means the bridge is off.

## Install

HACS:

1. HACS → Integrations → ⋮ → Custom repositories
2. Add `https://github.com/cmgj74/holiday-light-sync` as **Integration**
3. Install **Holiday Light Sync**
4. Restart Home Assistant

Manual: copy `custom_components/holiday_light_sync` into HA's
`config/custom_components/` and restart.

See [docs/CUTOVER.md](docs/CUTOVER.md) for configuration, verification and the
side-by-side cutover from the old shell-command automation.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q custom_components
```
