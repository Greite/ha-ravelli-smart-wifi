"""Sensor platform."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    REVOLUTIONS_PER_MINUTE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import RavelliConfigEntry, RavelliCoordinator, RavelliData
from .entity import RavelliEntity
from .models import (
    FAN_OPTIONS,
    KTR_AIR_STATUS_KEYS,
    KTR_STATUS_KEYS,
    REG_ALARM,
    STATUS_KEYS,
    STATUS_UNKNOWN,
    StoveModel,
)

ALARM_NONE = "none"


def _alarm(data: RavelliData) -> str:
    """Return the alarm text, the raw code when there is no text, or none."""
    if data.state.alarm_text:
        return data.state.alarm_text
    code = data.state.raw(REG_ALARM)
    return f"code {code}" if code else ALARM_NONE


def _status(data: RavelliData) -> str | None:
    """Return the status key; None gives the unknown state."""
    key = data.state.status_key
    return None if key == STATUS_UNKNOWN else key


@dataclass(frozen=True, kw_only=True)
class RavelliSensorDescription(SensorEntityDescription):
    """Describes one sensor and where its value comes from."""

    value_fn: Callable[[RavelliData], StateType]
    raw_fn: Callable[[RavelliData], int | None] | None = None
    exists_fn: Callable[[StoveModel], bool] = lambda model: True


SENSORS: tuple[RavelliSensorDescription, ...] = (
    RavelliSensorDescription(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=list(
            dict.fromkeys(
                [
                    *STATUS_KEYS.values(),
                    *KTR_STATUS_KEYS.values(),
                    *KTR_AIR_STATUS_KEYS.values(),
                ]
            )
        ),
        value_fn=_status,
        raw_fn=lambda data: data.state.status_code,
    ),
    RavelliSensorDescription(
        key="alarm",
        value_fn=_alarm,
        raw_fn=lambda data: data.state.raw(REG_ALARM),
    ),
    RavelliSensorDescription(
        key="ambient_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda data: data.state.ambient_temperature,
    ),
    RavelliSensorDescription(
        key="extractor_speed",
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.state.extractor_speed,
    ),
    RavelliSensorDescription(
        key="front_fan",
        device_class=SensorDeviceClass.ENUM,
        options=list(FAN_OPTIONS),
        value_fn=lambda data: data.state.front_fan,
        raw_fn=lambda data: (
            None
            if (register := data.state.front_fan_register) is None
            else data.state.raw(register)
        ),
        exists_fn=lambda model: model.ktr_ducting,
    ),
    RavelliSensorDescription(
        key="water_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda data: data.state.water_temperature,
        exists_fn=lambda model: model.has_water,
    ),
    RavelliSensorDescription(
        key="wifi_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.system.get("rssi"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RavelliConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors of one stove."""
    coordinator = entry.runtime_data
    async_add_entities(
        RavelliSensor(coordinator, description)
        for description in SENSORS
        if description.exists_fn(coordinator.model)
    )


class RavelliSensor(RavelliEntity, SensorEntity):
    """One value read from the stove."""

    entity_description: RavelliSensorDescription

    def __init__(
        self, coordinator: RavelliCoordinator, description: RavelliSensorDescription
    ) -> None:
        """Keep the description."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> StateType:
        """Return the decoded value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose the raw value of the status, the alarm and the front fan."""
        if self.entity_description.raw_fn is None:
            return None
        return {"raw_value": self.entity_description.raw_fn(self.coordinator.data)}
