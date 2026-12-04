"""Tests for the sensors and the device."""

import aiohttp
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import (
    CONF_HOST,
    CONF_MAC,
    CONF_MODEL,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.ravelli_smart_wifi.const import DOMAIN

from .fake_module import HOST, MAC, FakeModule
from .helpers import advance, entity_id_for

STATUS_OPTIONS = [
    "off",
    "ignition",
    "waiting_flame",
    "flame_present",
    "working",
    "final_cleaning",
    "eco_stop",
    "waiting_start",
    "brazier_cleaning",
    "alarm",
]


async def test_sensors_of_an_idle_stove(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The capture of an idle stove at 22 degrees."""
    status = hass.states.get(entity_id_for(hass, "sensor", "status"))
    assert status.state == "off"
    assert status.attributes["raw_value"] == 0
    assert status.attributes["options"] == STATUS_OPTIONS
    assert status.attributes["device_class"] == "enum"

    alarm = hass.states.get(entity_id_for(hass, "sensor", "alarm"))
    assert alarm.state == "none"
    assert alarm.attributes["raw_value"] == 0

    ambient = hass.states.get(entity_id_for(hass, "sensor", "ambient_temperature"))
    assert ambient.state == "22.0"
    assert ambient.attributes["unit_of_measurement"] == "°C"
    assert ambient.attributes["device_class"] == "temperature"
    assert ambient.attributes["state_class"] == "measurement"


async def test_there_is_no_flue_gas_temperature(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The module leaves register 4 at 0 while the flue gas is hot."""
    assert (
        er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{MAC}_flue_temperature"
        )
        is None
    )


async def test_wifi_signal_is_off_by_default(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """It exists in the registry, disabled, and has no state."""
    entity_id = entity_id_for(hass, "sensor", "wifi_signal")

    entry = er.async_get(hass).async_get(entity_id)
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(entity_id) is None


@pytest.mark.usefixtures("enable_all_entities")
async def test_sensors_once_enabled(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The signal is in dBm."""
    signal_id = entity_id_for(hass, "sensor", "wifi_signal")
    signal = hass.states.get(signal_id)
    assert signal.state == "-74"
    assert signal.attributes["unit_of_measurement"] == "dBm"
    assert signal.attributes["device_class"] == "signal_strength"
    entry = er.async_get(hass).async_get(signal_id)
    assert entry.entity_category is EntityCategory.DIAGNOSTIC


async def test_status_follows_the_stove(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_module: FakeModule,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The next poll shows the new status and temperatures."""
    fake_module.common[2] = 4
    fake_module.categories[2][0] = 43

    await advance(hass, freezer)

    assert hass.states.get(entity_id_for(hass, "sensor", "status")).state == "working"
    ambient = hass.states.get(entity_id_for(hass, "sensor", "ambient_temperature"))
    assert ambient.state == "21.5"


async def test_extractor_speed(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_module: FakeModule,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Enabled by default, in revolutions per minute."""
    entity_id = entity_id_for(hass, "sensor", "extractor_speed")
    extractor = hass.states.get(entity_id)
    assert extractor.state == "0"
    assert extractor.attributes["unit_of_measurement"] == "rpm"
    assert extractor.attributes["state_class"] == "measurement"

    fake_module.categories[2][5] = 101
    await advance(hass, freezer)
    assert hass.states.get(entity_id).state == "1260"

    del fake_module.categories[2][5]
    await advance(hass, freezer)
    assert hass.states.get(entity_id).state == STATE_UNKNOWN


@pytest.mark.parametrize("code", [5, 8, 9, 42])
async def test_unknown_status_code(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_module: FakeModule,
    freezer: FrozenDateTimeFactory,
    code: int,
) -> None:
    """A code never seen on hardware gives the unknown state and keeps the code."""
    fake_module.common[2] = code

    await advance(hass, freezer)

    status = hass.states.get(entity_id_for(hass, "sensor", "status"))
    assert status.state == STATE_UNKNOWN
    assert status.attributes["raw_value"] == code


async def test_alarm_message(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_module: FakeModule,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The module sends the alarm text itself."""
    fake_module.common.update({2: 8, 3: 5})
    fake_module.extra["alr"] = "AL05 NO IGNITION"

    await advance(hass, freezer)

    alarm = hass.states.get(entity_id_for(hass, "sensor", "alarm"))
    assert alarm.state == "AL05 NO IGNITION"
    assert alarm.attributes["raw_value"] == 5
    status = hass.states.get(entity_id_for(hass, "sensor", "status"))
    assert status.state == STATE_UNKNOWN


async def test_alarm_without_a_text_shows_its_code(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_module: FakeModule,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Never "none" while the alarm register is set."""
    alarm_id = entity_id_for(hass, "sensor", "alarm")
    assert hass.states.get(alarm_id).state == "none"
    fake_module.common.update({2: 8, 3: 5})
    fake_module.extra["alr"] = ""

    await advance(hass, freezer)

    assert hass.states.get(alarm_id).state == "code 5"


async def test_missing_register_gives_an_unknown_state(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_module: FakeModule,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The other sensors keep working."""
    del fake_module.categories[2][0]

    await advance(hass, freezer)

    ambient = hass.states.get(entity_id_for(hass, "sensor", "ambient_temperature"))
    assert ambient.state == STATE_UNKNOWN
    assert hass.states.get(entity_id_for(hass, "sensor", "status")).state == "off"


async def test_sensors_follow_the_availability_of_the_module(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_module: FakeModule,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Unplugging the stove makes the entities unavailable, not stale."""
    entity_id = entity_id_for(hass, "sensor", "status")

    fake_module.error = aiohttp.ClientConnectionError()
    await advance(hass, freezer)
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE

    fake_module.error = None
    await advance(hass, freezer)
    assert hass.states.get(entity_id).state == "off"


async def test_device(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """One device per module, tied to its MAC address."""
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, MAC), init_integration.entry_id
    )

    assert device is not None
    assert device.name == "Ravelli AIR-RDS"
    assert device.manufacturer == "Ravelli"
    assert device.model == "AIR-RDS"
    assert device.sw_version == "0.51"
    assert device.configuration_url == f"http://{HOST}"
    assert device.connections == {(dr.CONNECTION_NETWORK_MAC, MAC)}


async def test_entry_without_a_mac_address(
    hass: HomeAssistant, fake_module: FakeModule
) -> None:
    """The entry id replaces the MAC address in the identifiers."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Ravelli AIR-RDS",
        data={CONF_HOST: HOST, CONF_MODEL: 7, CONF_MAC: None},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_status"
    )
    assert entity_id is not None
    assert hass.states.get(entity_id).state == "off"
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert device is not None
    assert device.connections == set()
