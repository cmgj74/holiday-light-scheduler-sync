# Holiday Light Sync

Home Assistant custom integration for Eaveglow-driven WLED and Govee holiday lights.

## Status

Phase 1 scaffold: config flow, controller coordinator, status sensor and a dry-run button.
The current Eaveglow shell-command automation remains the active look writer during development.

## What this will do

- Read `/eaveglow.json` and `/eaveglow-library.json` from the Eaveglow controller.
- Read live WLED state and compile/apply looks in-process (Phase 2).
- Own the random-look schedule instead of a shell-command automation (Phase 3).
- Optionally drive a Govee cone tree with matching scenes/colors (Phase 4).

The controller serves data only. No Python is downloaded from or executed on the controller.

## Install (later)

HACS custom repository, or copy `custom_components/holiday_light_sync` into HA's `config/custom_components/`.
