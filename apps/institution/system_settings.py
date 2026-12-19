"""Settings an Admin can change without a deployment. Defaults come from docs/01 section 1.2."""

from dataclasses import dataclass

from .models import SystemSetting


@dataclass(frozen=True)
class Setting:
    default: object
    value_type: str


SETTINGS = {
    "assignment_mode": Setting("auto", "choice"),
    "auto_close_days": Setting(7, "integer"),
    "reopen_days": Setting(14, "integer"),
}


def get_settings():
    saved = dict(
        SystemSetting.objects.filter(setting_key__in=SETTINGS).values_list("setting_key", "value")
    )
    return {key: saved.get(key, setting.default) for key, setting in SETTINGS.items()}
