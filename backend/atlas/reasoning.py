"""Market-analysis reasoning defaults and request deadlines."""

PREFERRED_EFFORT = "medium"
EXTENDED_TIMEOUT = 600


def analysis_timeout(effort):
    return EXTENDED_TIMEOUT if effort in ("high", "xhigh", "max", "ultra", "persistent") else 145


def selected_model(options, model):
    if model:
        return next((m for m in options if m["id"] == model), None)
    return next((m for m in options if m.get("default")), None)
