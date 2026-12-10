"""Constants for Holiday Light Scheduler & Sync."""

from datetime import time

DOMAIN = "holiday_light_scheduler_sync"

CONF_HOST = "host"
DEFAULT_HOST = "192.168.1.230"

CONF_MIN_MINUTES = "min_minutes"
CONF_MAX_MINUTES = "max_minutes"
CONF_SUNSET_OFFSET = "sunset_offset_minutes"
CONF_CUTOFF_HOUR = "cutoff_hour"          # legacy, kept for migration
CONF_CUTOFF_MINUTE = "cutoff_minute"      # legacy, kept for migration
CONF_CUTOFF_TIME = "cutoff_time"
CONF_SWITCH_ENTITIES = "switch_entities"
CONF_MODE = "mode"
CONF_EXACT_LOOK = "exact_look"
CONF_FAVORITE_EFFECTS = "favorite_effects"
CONF_SPEED_MIN = "speed_min"
CONF_SPEED_MAX = "speed_max"
CONF_INTENSITY_MIN = "intensity_min"
CONF_INTENSITY_MAX = "intensity_max"
CONF_WARM_LOOKS = "warm_looks"
CONF_FESTIVE_MIX = "festive_mix"
CONF_FESTIVE_ONLY = "festive_only"

CONF_GOVEE_ENTITY = "govee_entity"
CONF_GOVEE_ENTITIES = "govee_entities"
CONF_GOVEE_AUTO = "govee_auto"
CONF_TWINKLY_ENTITY = "twinkly_entity"
CONF_TWINKLY_ENTITIES = "twinkly_entities"
CONF_TWINKLY_AUTO = "twinkly_auto"
CONF_HUE_ENTITY = "hue_entity"
CONF_HUE_ENTITIES = "hue_entities"
CONF_HUE_AUTO = "hue_auto"
CONF_MIRROR_HOSTS = "mirror_hosts"
CONF_PER_LED_HOSTS = "per_led_hosts"
CONF_MIRROR_PALETTES = "mirror_palettes"
CONF_PALETTE_AUTO_SYNC = "palette_auto_sync"
CONF_LIBRARY_SOURCE = "library_source"
CONF_MIRROR_BRIGHTNESS = "mirror_brightness"
CONF_ENDPOINT_WAIT_TIMEOUT = "endpoint_wait_timeout"
# Replaces the old `mode` dropdown (random/exact/adapted): True = rebuild
# library looks as recipes tailored to the user's zones; False = replay
# authored looks faithfully (exact).
CONF_ADAPT_LIBRARY = "adapt_library"
CONF_LIBRARY_URL = "library_url"
CONF_ENABLED = "enabled"
CONF_LOOK_MODE = "look_mode"
CONF_STATIC_COLORS_PAL = "static_colors_palettes"
CONF_SEASON_PALETTE_SPEED = "season_palette_speed"
CONF_SEASON_PALETTE_INTENSITY = "season_palette_intensity"

# Human-readable labels shown in the UI selector (keyed by the LOOK_MODES value).
# "mix" is no longer offered: checking 2+ modes already rotates between them.
# The label is kept only so legacy stored "mix" options still resolve.
LOOK_MODE_LABELS = {
    "random": "Play library looks (Eaveglow)",
    "static": "Static",
    "variegated": "Variegated",
    "mix": "Mix (all modes rotating)",
    "season_palette": "Season palette (rotating)",
    "wled_effect_no_segments": "WLED no segments (favorite effects)",
}
LOOK_MODES = ["random", "static", "variegated", "season_palette", "wled_effect_no_segments"]
CONF_MORNING_ENABLED = "morning_enabled"
CONF_MORNING_MINUTES_BEFORE_SUNRISE = "morning_minutes_before_sunrise"

LIBRARY_SOURCE_BUNDLED = "bundled"
LIBRARY_SOURCE_CONTROLLER = "controller"
LIBRARY_SOURCE_URL = "url"
LIBRARY_SOURCE_AUTO = "auto"
LIBRARY_SOURCES = [
    LIBRARY_SOURCE_AUTO,
    LIBRARY_SOURCE_BUNDLED,
    LIBRARY_SOURCE_CONTROLLER,
    LIBRARY_SOURCE_URL,
]

DEFAULT_OPTIONS = {
    CONF_ENABLED: True,
    CONF_MIN_MINUTES: 5,
    CONF_MAX_MINUTES: 10,
    CONF_SUNSET_OFFSET: 0,
    CONF_CUTOFF_TIME: "23:00:00",
    CONF_SWITCH_ENTITIES: [],
    CONF_MODE: "random",
    CONF_SPEED_MIN: 75,
    CONF_SPEED_MAX: 110,
    CONF_INTENSITY_MIN: 120,
    CONF_INTENSITY_MAX: 160,
    CONF_WARM_LOOKS: False,
    CONF_FESTIVE_MIX: True,
    CONF_GOVEE_ENTITY: "",
    CONF_GOVEE_ENTITIES: [],
    CONF_GOVEE_AUTO: True,
    CONF_TWINKLY_ENTITY: "",
    CONF_TWINKLY_ENTITIES: [],
    CONF_TWINKLY_AUTO: True,
    CONF_HUE_ENTITY: "",
    CONF_HUE_ENTITIES: [],
    CONF_HUE_AUTO: True,
    CONF_MIRROR_HOSTS: [],
    CONF_PER_LED_HOSTS: [],
    CONF_MIRROR_PALETTES: True,
    CONF_MIRROR_BRIGHTNESS: True,
    CONF_ENDPOINT_WAIT_TIMEOUT: 90,
    CONF_ADAPT_LIBRARY: True,
    CONF_PALETTE_AUTO_SYNC: True,
    CONF_LIBRARY_SOURCE: LIBRARY_SOURCE_AUTO,
    CONF_LIBRARY_URL: "",
    CONF_LOOK_MODE: "random",
    CONF_STATIC_COLORS_PAL: {
        "christmas": ["red", "green", "gold", "white", "orange", "purple", "blue", "silver"],
        "halloween": ["orange", "purple", "black", "gold"],
        "thanksgiving": ["orange", "brown", "gold", "sienna"],
        "valentines": ["red", "pink", "magenta", "black"],
        "easter": ["pink", "yellow", "purple", "lime"],
        "st_patricks": ["green", "lime"],
        "july_4th": ["red", "white", "blue"],
        "diwali": ["orange", "gold", "yellow", "red"],
        "hanukkah": ["blue", "white", "silver"],
        "mardi_gras": ["purple", "green", "gold"],
        "memorial_day": ["red", "white", "blue"],
        "new_year": ["gold", "silver", "black", "white"],
        "pride": ["red", "orange", "yellow", "green", "blue", "purple"],
        "cinco_de_mayo": ["red", "white", "green", "orange", "pink"],
        "normal": ["white", "warm_white", "cool_white"],
    },
    CONF_SEASON_PALETTE_SPEED: 128,
    CONF_SEASON_PALETTE_INTENSITY: 128,
    CONF_MORNING_ENABLED: False,
    CONF_MORNING_MINUTES_BEFORE_SUNRISE: 30,
}

PLATFORMS = ["button", "number", "select", "sensor", "switch"]
