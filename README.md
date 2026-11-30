# Holiday Light Sync

Home Assistant custom integration for Eaveglow-driven WLED and Govee holiday lights.

## Status

Phase 4 complete: an optional Govee bridge maps the active Eaveglow season to a Govee scene and calls `light.turn_on` when a look is applied. It runs side-by-side with the existing Eaveglow shell-command automation; disable that old automation only after a full day of parity.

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

## Install (later)

HACS custom repository, or copy `custom_components/holiday_light_sync` into HA's `config/custom_components/`.
