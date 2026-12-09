"""Tests for the ducting selects of a KTR-AIR BLDC stove."""

from homeassistant.const import CONF_HOST, CONF_MAC, CONF_MODEL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.ravelli_smart_wifi.const import DOMAIN

from .fake_module import HOST, MAC, PATH_SET, FakeModule
from .helpers import entity_id_for

# Category 6 of the stove of issue 3, ducting configuration 2.
CONFIG_2 = {
    175: 2,
    183: 20,
    184: 20,
    185: 20,
    186: 0,
    187: 6,
    188: 1,
    189: 2,
    190: 1,
    191: 0,
    192: 0,
    193: 0,
}

# Ducting configuration 4 of the stove of issue 10, its two fan registers
# only: rear fan at P2 and front fan at P5 on the page of the module.
CONFIG_4 = {175: 4, 187: 2, 188: 5}


async def setup_ktr(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, ducting: dict[int, int]
) -> FakeModule:
    """Set up a KTR-AIR BLDC stove with the given category 6."""
    module = FakeModule(model=8)
    module.categories[6] = dict(ducting)
    module.install(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Ravelli",
        unique_id=MAC,
        data={CONF_HOST: HOST, CONF_MODEL: 8, CONF_MAC: MAC},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return module


async def test_rear_left_fan_of_configuration_2(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The value read against the vendor app of a stove in configuration 2."""
    await setup_ktr(hass, aioclient_mock, CONFIG_2)

    select = hass.states.get(entity_id_for(hass, "select", "ducting_fan"))
    assert select.state == "1"
    assert select.attributes["options"] == ["0", "1", "2", "3", "4", "5", "auto"]
    assert hass.states.async_entity_ids("select") == [select.entity_id]


async def test_rear_left_fan_of_configuration_4(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Register 187 followed the rear fan on the page of the module."""
    await setup_ktr(hass, aioclient_mock, CONFIG_4)

    select = hass.states.get(entity_id_for(hass, "select", "ducting_fan"))
    assert select.state == "2"
    assert hass.states.async_entity_ids("select") == [select.entity_id]


@pytest.mark.parametrize(
    ("ducting", "register"), [(CONFIG_2, "188"), (CONFIG_4, "187")]
)
@pytest.mark.parametrize(("option", "value"), [("3", 3), ("auto", 6), ("0", 0)])
async def test_select_writes_its_register(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    ducting: dict[int, int],
    register: str,
    option: str,
    value: int,
) -> None:
    """The raw value of the option is written to its register and shows at once."""
    module = await setup_ktr(hass, aioclient_mock, ducting)
    entity_id = entity_id_for(hass, "select", "ducting_fan")

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id, "option": option},
        blocking=True,
    )

    assert module.count(PATH_SET, regId=register, value=str(value)) == 1
    assert module.count(PATH_SET) == 1
    assert hass.states.get(entity_id).state == option


@pytest.mark.parametrize("register", [189, 190])
async def test_direction_and_split_are_not_written(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, register: int
) -> None:
    """They moved no air on the stove read: they are not writable any more."""
    module = await setup_ktr(hass, aioclient_mock, CONFIG_2)
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data

    with pytest.raises(ServiceValidationError) as err:
        await coordinator.async_write_register(register, 1)

    assert err.value.translation_key == "register_not_writable"
    assert module.count(PATH_SET) == 0


async def test_removed_selects_leave_the_registry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The direction and split selects of the betas leave no orphan."""
    registry = er.async_get(hass)
    for key in ("ducting_direction", "ducting_split"):
        registry.async_get_or_create("select", DOMAIN, f"{MAC}_{key}")

    await setup_ktr(hass, aioclient_mock, CONFIG_2)

    for key in ("ducting_direction", "ducting_split"):
        assert registry.async_get_entity_id("select", DOMAIN, f"{MAC}_{key}") is None


@pytest.mark.parametrize("config", [0, 1, 3])
async def test_no_select_outside_configurations_2_and_4(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config: int
) -> None:
    """The rear left fan was only read in configurations 2 and 4."""
    await setup_ktr(hass, aioclient_mock, CONFIG_2 | {175: config})

    assert not hass.states.async_entity_ids("select")


async def test_select_unavailable_when_the_configuration_changes(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Nothing is shown or written once the stove leaves configuration 2."""
    module = await setup_ktr(hass, aioclient_mock, CONFIG_2)
    module.categories[6][175] = 3
    await hass.config_entries.async_entries(DOMAIN)[0].runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(entity_id_for(hass, "select", "ducting_fan")).state == (
        "unavailable"
    )


async def test_no_select_on_another_board(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """AIR-RDS has none of these registers."""
    assert not hass.states.async_entity_ids("select")


@pytest.mark.parametrize(
    ("ducting", "register", "config"),
    [(CONFIG_2, 188, config) for config in (None, 0, 1, 3, 4)]
    + [(CONFIG_4, 187, config) for config in (None, 0, 1, 2, 3)],
)
async def test_no_write_once_the_configuration_changes(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    ducting: dict[int, int],
    register: int,
    config: int | None,
) -> None:
    """The configuration is read again under the lock before each write.

    A command waiting for the lock must not reach a register whose meaning
    changed since the last poll.
    """
    module = await setup_ktr(hass, aioclient_mock, ducting)
    if config is None:
        del module.categories[6][175]
    else:
        module.categories[6][175] = config
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data

    with pytest.raises(ServiceValidationError):
        await coordinator.async_write_register(register, 1)

    assert module.count(PATH_SET) == 0


@pytest.mark.parametrize("register", [187, 188])
async def test_no_write_on_a_stove_set_up_in_another_configuration(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, register: int
) -> None:
    """The model table allows the registers; the stove's configuration does not.

    In configuration 3, 187 is the front fan.
    """
    module = await setup_ktr(hass, aioclient_mock, CONFIG_2 | {175: 3})
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data

    with pytest.raises(ServiceValidationError) as err:
        await coordinator.async_write_register(register, 3)

    assert err.value.translation_key == "ducting_setup_not_verified"
    assert module.count(PATH_SET) == 0


async def test_no_write_when_the_module_reports_another_model(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The fresh read also checks the model."""
    module = await setup_ktr(hass, aioclient_mock, CONFIG_2)
    module.model = 7
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data

    with pytest.raises(HomeAssistantError) as err:
        await coordinator.async_write_register(188, 3)

    assert err.value.translation_key == "model_mismatch"
    assert module.count(PATH_SET) == 0
