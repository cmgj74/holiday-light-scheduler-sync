# Cutover guide

The integration runs **side-by-side** with the existing Eaveglow shell-command
automation. Both may apply looks during the parity period; that is expected.

## 1. Install

### Home Assistant 2026.11+ (Marketplace)

HACS is built into Home Assistant as **Marketplace** from 2026.11; standalone
HACS cannot be installed on these versions.

1. **Settings → Marketplace** (accept the one-time risk notice if shown)
2. Upper-right → **Add from link**
3. Enter `https://github.com/cmgj74/holiday-light-sync` under **GitHub link**
4. Select **Add** and connect a GitHub account if prompted
5. Find **Holiday Light Sync** → **Install**
6. The setup flow should open directly; restart only if Home Assistant asks

### Home Assistant 2026.10 or older (HACS)

1. HACS → Integrations → ⋮ → Custom repositories
2. Add `https://github.com/cmgj74/holiday-light-sync` as **Integration**
3. Install **Holiday Light Sync**
4. Restart Home Assistant

### Manual install (any version)

Copy `custom_components/holiday_light_sync` into HA's
`config/custom_components/` and restart.

## 2. Configure

Settings → Devices & services → Add integration → **Holiday Light Sync**.

Enter the Eaveglow controller address (for example `192.168.1.230`). The config
flow checks `/eaveglow.json` and WLED `/json` before saving.

Then open the integration's **Configure** button:

- enable/disable the built-in scheduler
- set delay, cutoff, mode, speed and intensity
- enable **Auto-discover Govee light entities**, or add lights under **Additional Govee lights**
- choose one or more Govee scenes per season (they rotate on each look application,
  applied to every selected light)

After changing Govee lights, **reopen the options form** — scene dropdowns
are populated from the combined `effect_list`, including DIY scenes.

## 3. Verify side-by-side

- Press **Apply look (dry run)** — the notification should show a season, mode and summary.
- Press **Apply look now** — WLED should change; if the Govee entity is set, the matching scene should fire.
- After a real Apply, check the status sensor attributes: `last_summary`, `last_mode`, `last_season`. A dry run does not set them.
- Let it run through at least one full evening (sunset → cutoff) before cutover.

## 4. Cut over

1. In HA, disable the old automation `wled_sunset_random_look`
   (Settings → Automations → WLED - Random look until cutoff → turn off).
   If it has already been removed, skip this step.
2. Leave the shell command and `sensor.eaveglow_settings` in place for a few days
   in case you need to roll back.
3. Confirm the integration's scheduler is still applying looks on its own.

## 5. Roll back

- Turn off the integration's **Scheduler enabled** switch.
- Re-enable the old `wled_sunset_random_look` automation.

Nothing on the controller changes during cutover: it still serves only
`/eaveglow.json` and WLED API data. The look library comes from the config
entry's **Look library source**, which defaults to **auto** (read the controller
version, fetch the matching GitHub tag, fall back to the bundled snapshot).
No Python is downloaded from the controller.
