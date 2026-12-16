"""Constants for the Marshal integration."""

from typing import Final

DOMAIN: Final = "marshal"

CONF_URL: Final = "url"
CONF_TOKEN: Final = "token"
# Option: ISO 4217 code of the currency Marshal's costs are in (Marshal reports costs without one).
CONF_CURRENCY: Final = "currency"

# The Marshal API version this component speaks. Marshal lists supported versions at /api/versions.
API_VERSION: Final = "1.0"
API_PREFIX: Final = "/api/v1"

# Scope the token needs for the AI Task entity (besides conversation:write for Assist).
AI_TASK_SCOPE: Final = "aitasks:write"

# Scope every reauthentication needs; the AI task scope is added only when a rejected AI task started it.
CONVERSATION_SCOPE: Final = "conversation:write"
# Key in the reauth flow's context that names the scope to require besides CONVERSATION_SCOPE.
CONTEXT_REQUIRED_SCOPE: Final = "required_scope"

# Stats sections of `GET /api/v1/stats` and the scope that lets a token read each.
SECTION_SCOPES: Final = {"cost": "stats:cost", "attention": "stats:attention", "tasks": "stats:tasks"}
SCHEDULE_SCOPE: Final = "stats:schedule"
SCAN_INTERVAL_SECONDS: Final = 60
# The schedule is read this far ahead for the calendar's current event; Marshal allows at most 62 days.
SCHEDULE_LOOKAHEAD_DAYS: Final = 7
MAX_SCHEDULE_DAYS: Final = 62
# Marshal does not predict durations; a run is shown as an event of this length.
EVENT_MINUTES: Final = 15

SUPPORTED_LANGUAGES: Final = ["de", "en"]
