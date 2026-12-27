"""Nothing to fill in: the house position comes from Home Assistant."""

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class HouseRadarFlow(ConfigFlow, domain=DOMAIN):
    """One confirmation step."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm and finish."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="House Radar", data={})
