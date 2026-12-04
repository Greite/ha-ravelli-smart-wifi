"""Tests for the register model."""

from datetime import datetime
from typing import Any

import pytest

from custom_components.ravelli_smart_wifi.models import (
    SUPPORTED_MODELS,
    InvalidPayloadError,
    RegisterNotWritableError,
    StoveModel,
    StoveState,
    ValueOutOfRangeError,
    encode_clock,
    from_bcd,
    parse_registers,
    to_bcd,
    validate_write,
)

MAIN = [[0, 44], [2, 0], [3, 0], [4, 0], [5, 0], [37, 0], [50, 22], [51, 1]]


def payload(params: list[list[int]], **extra: Any) -> dict[str, Any]:
    """Build the answer to a category read."""
    return {
        "params": params,
        "model": 7,
        "flame": 255,
        "alr": "",
        "name": "NO NAME",
        **extra,
    }


def state(registers: dict[int, int], **extra: Any) -> StoveState:
    """Build a state from a register mapping."""
    params = [[register, value] for register, value in registers.items()]
    return StoveState.from_payloads([payload(params, **extra)])


def test_main_registers_are_decoded() -> None:
    """A capture of an idle AIR-RDS stove decodes to readable values."""
    decoded = StoveState.from_payloads([payload(MAIN)])

    assert decoded.model == 7
    assert decoded.status_code == 0
    assert decoded.status_key == "off"
    assert decoded.ambient_temperature == 22.0
    assert decoded.setpoint == 22
    assert decoded.power == 1
    assert decoded.extractor_speed == 0
    assert decoded.flame is None
    assert decoded.alarm_text == ""
    assert decoded.name == "NO NAME"
    assert decoded.is_on is False
    assert decoded.has_alarm is False


def test_categories_are_merged_and_the_last_answer_wins() -> None:
    """Registers of all categories end up in one state."""
    decoded = StoveState.from_payloads(
        [
            payload(MAIN),
            payload([[2, 0], [24, 0], [25, 19], [184, 5], [185, 22]]),
            payload([[2, 4], [73, 0], [74, 1]], flame=1, alr=" AL05 NO IGNITION "),
        ]
    )

    assert decoded.raw(185) == 22
    assert decoded.raw(74) == 1
    assert decoded.raw(999) is None
    assert decoded.status_key == "working"
    assert decoded.flame == 1
    assert decoded.alarm_text == "AL05 NO IGNITION"


@pytest.mark.parametrize(
    ("code", "key", "is_on", "is_igniting", "in_alarm"),
    [
        (0, "off", False, False, False),
        (1, "ignition", True, True, False),
        (2, "waiting_flame", True, True, False),
        (3, "flame_present", True, True, False),
        (4, "working", True, False, False),
        # Never seen on hardware: no key, and on is the safe side.
        (5, "unknown", True, False, False),
        (6, "final_cleaning", False, False, False),
        (7, "eco_stop", True, False, False),
        # Never seen on hardware: no key, but turning on is refused.
        (8, "unknown", False, False, True),
        (9, "unknown", False, False, True),
        (42, "unknown", True, False, False),
    ],
)
def test_status_table(
    code: int, key: str, is_on: bool, is_igniting: bool, in_alarm: bool
) -> None:
    """Every status code has a key and the flags the safety rules use."""
    decoded = state({2: code})

    assert decoded.status_key == key
    assert decoded.is_on is is_on
    assert decoded.is_igniting is is_igniting
    assert decoded.in_alarm is in_alarm


@pytest.mark.parametrize(
    ("code", "key", "is_on", "is_igniting"),
    [
        (0, "off", False, False),
        (1, "waiting_start", True, True),
        (2, "ignition", True, True),
        (3, "unknown", True, False),
        (4, "flame_present", True, True),
        (5, "working", True, False),
        (6, "unknown", True, False),
        # Also the periodic cleaning, which restarts the stove: never off.
        (7, "final_cleaning", True, False),
        # Restarts by itself.
        (8, "eco_stop", True, False),
        (9, "unknown", True, False),
    ],
)
def test_ktr_air_bldc_status_table(
    code: int, key: str, is_on: bool, is_igniting: bool
) -> None:
    """Model 8 codes read on its remote; only 0 is off."""
    decoded = state({2: code}, model=8)

    assert decoded.status_key == key
    assert decoded.is_on is is_on
    assert decoded.is_igniting is is_igniting
    assert decoded.in_alarm is False


@pytest.mark.parametrize(
    ("registers", "expected"), [({0: 44, 6: 21}, 21.0), ({0: 44, 6: 0}, None)]
)
def test_ktr_air_bldc_ambient_is_register_6_in_degrees(
    registers: dict[int, int], expected: float | None
) -> None:
    """Register 0 stays at 0 on model 8; register 6 matches its remote."""
    assert state({2: 5, **registers}, model=8).ambient_temperature == expected


@pytest.mark.parametrize(
    ("raw", "expected"), [(0, "0"), (3, "3"), (5, "5"), (6, "auto"), (7, None)]
)
def test_front_fan(raw: int, expected: str | None) -> None:
    """Raw 6 was read as AUTO on the remote; other values are the speed."""
    assert state({2: 5, 175: 3, 187: raw, 188: 1}, model=8).front_fan == expected


@pytest.mark.parametrize(
    ("config", "register"),
    [(3, 187), (0, None), (1, None), (2, None), (4, None), (None, None)],
)
def test_front_fan_register_follows_the_ducting_configuration(
    config: int | None, register: int | None
) -> None:
    """Only configuration 3 has a front fan read on a stove.

    In configuration 2 the app's "Vent. front" (188) drives the rear air.
    """
    registers = {2: 5, 187: 6, 188: 1} | ({} if config is None else {175: config})
    decoded = state(registers, model=8)

    assert decoded.front_fan_register == register
    assert decoded.front_fan == {187: "auto", None: None}[register]


def test_manual_set_point_has_no_temperature() -> None:
    """Raw 41 means manual mode, not 41 degrees."""
    decoded = state({2: 0, 50: 41})

    assert decoded.is_manual is True
    assert decoded.setpoint is None


def test_missing_registers_give_none() -> None:
    """A category answer without the usual registers must not raise."""
    decoded = state({2: 4})

    assert decoded.ambient_temperature is None
    assert decoded.setpoint is None
    assert decoded.is_manual is False
    assert decoded.power is None
    assert decoded.extractor_speed is None
    assert decoded.water_temperature is None
    assert decoded.water_setpoint is None


@pytest.mark.parametrize(
    ("raw", "rpm"), [(101, 1260), (131, 1560), (253, 2780), (0, 0)]
)
def test_extractor_speed_in_revolutions_per_minute(raw: int, rpm: int) -> None:
    """Readings of a real stove: rpm = raw x 10 + 250, and 0 when stopped."""
    assert state({2: 4, 5: raw}).extractor_speed == rpm


def test_zero_ambient_temperature_means_no_reading() -> None:
    """The vendor UI shows dashes for a raw value of 0."""
    assert state({2: 0, 0: 0}).ambient_temperature is None


def test_half_degrees_are_kept() -> None:
    """The ambient probe has a resolution of half a degree."""
    assert state({2: 0, 0: 43}).ambient_temperature == 21.5


def test_alarm_register_raises_the_alarm_flag() -> None:
    """An alarm code counts even when the status is not an alarm status."""
    assert state({2: 4, 3: 4}).has_alarm is True
    assert state({2: 0, 3: 4}).has_alarm is True
    assert state({2: 8, 3: 0}).has_alarm is True
    assert state({2: 9, 3: 0}).has_alarm is True
    assert state({2: 4, 3: 0}).has_alarm is False


def test_water_registers() -> None:
    """The hydro model adds a water probe and a water set point."""
    assert state({2: 4, 1: 45, 49: 60}).water_temperature == 45
    assert state({2: 4, 1: 45, 49: 60}).water_setpoint == 60
    assert state({2: 4, 1: 0, 49: 81}).water_temperature is None
    assert state({2: 4, 1: 0, 49: 81}).water_setpoint is None


@pytest.mark.parametrize(
    "answer",
    [
        None,
        [],
        "text",
        {},
        {"params": None},
        {"params": [[1]]},
        {"params": [[1, 2, 3]]},
        {"params": [["1", 2]]},
        {"params": [[1, 2.5]]},
        {"params": [[1, True]]},
        {"params": ["12"]},
    ],
)
def test_malformed_answers_are_rejected(answer: Any) -> None:
    """Anything that is not a list of integer pairs is refused."""
    with pytest.raises(InvalidPayloadError):
        parse_registers(answer)


@pytest.mark.parametrize(
    "row",
    [[2, "Living room"], ["Living room", 0], "Living room", [1, 2, "Living room"]],
)
def test_malformed_row_error_holds_no_value(row: Any) -> None:
    """The error reaches the log: it describes the row, never its content."""
    with pytest.raises(InvalidPayloadError) as err:
        parse_registers({"params": [[0, 44], row]})

    assert "Living room" not in str(err.value)
    assert "entry 1" in str(err.value)


def test_status_register_is_required() -> None:
    """A state without a status cannot be trusted."""
    with pytest.raises(InvalidPayloadError):
        StoveState.from_payloads([payload([[0, 44]])])


def test_no_answer_is_rejected() -> None:
    """At least one category is needed."""
    with pytest.raises(InvalidPayloadError):
        StoveState.from_payloads([])


def test_model_must_be_a_number() -> None:
    """The model code drives the register table."""
    with pytest.raises(InvalidPayloadError):
        StoveState.from_payloads([payload(MAIN, model="7")])


def test_supported_models() -> None:
    """Eight model codes, with the categories each one polls."""
    assert sorted(SUPPORTED_MODELS) == [1, 5, 6, 7, 8, 11, 12, 14]
    assert SUPPORTED_MODELS[1].name == "AIR-TOUCH"
    assert SUPPORTED_MODELS[5].name == "KTR-AIR"
    assert SUPPORTED_MODELS[6].name == "KTR-HYDRO"
    assert SUPPORTED_MODELS[7].name == "AIR-RDS"
    assert SUPPORTED_MODELS[8].name == "KTR-AIR BLDC"
    assert SUPPORTED_MODELS[11].name == "HYDRO-RDS"
    assert SUPPORTED_MODELS[12].name == "ECO-RDS"
    assert SUPPORTED_MODELS[14].name == "STILO"
    assert SUPPORTED_MODELS[1].categories == (2,)
    assert SUPPORTED_MODELS[5].categories == (2,)
    assert SUPPORTED_MODELS[6].categories == (2,)
    assert SUPPORTED_MODELS[7].categories == (2, 6, 11)
    assert SUPPORTED_MODELS[8].categories == (2, 6)
    assert SUPPORTED_MODELS[11].categories == (2, 11)
    assert SUPPORTED_MODELS[12].categories == (2, 11)
    assert SUPPORTED_MODELS[14].categories == (2,)
    assert SUPPORTED_MODELS[1].off_verified
    assert SUPPORTED_MODELS[7].has_ducting and not SUPPORTED_MODELS[7].has_water
    for code in (6, 11):
        assert SUPPORTED_MODELS[code].has_water
        assert not SUPPORTED_MODELS[code].has_ducting
    for code in (1, 5, 8, 12, 14):
        assert not SUPPORTED_MODELS[code].has_water
        assert not SUPPORTED_MODELS[code].has_ducting


@pytest.mark.parametrize("model", [11, 12, 14])
@pytest.mark.parametrize("code", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 42])
def test_unread_board_status_means_nothing(model: int, code: int) -> None:
    """No code was read on these boards: each is unknown, on and not igniting."""
    decoded = state({2: code}, model=model)

    assert decoded.status_key == "unknown"
    assert decoded.is_on is True
    # Off is never held back waiting for a flame nobody saw on this board.
    assert decoded.is_igniting is False
    assert decoded.in_alarm is False
    assert SUPPORTED_MODELS[model].off_verified is False


@pytest.mark.parametrize(
    ("code", "key", "is_on", "igniting"),
    [
        (0, "off", False, False),
        (1, "waiting_start", True, True),
        (2, "ignition", True, True),
        (3, "unknown", True, False),
        (4, "flame_present", True, True),
        (5, "working", True, False),
        # Read on the display two hours into work, then back to work.
        (6, "brazier_cleaning", True, False),
        (7, "final_cleaning", True, False),
        # Eco stop restarts by itself.
        (8, "eco_stop", True, False),
        (9, "unknown", True, False),
        # "ALARM" on the display, once, with AL7: it stays on, off is sent.
        (10, "alarm", True, False),
        (42, "unknown", True, False),
    ],
)
def test_ktr_air_status(code: int, key: str, is_on: bool, igniting: bool) -> None:
    """Model 5 codes read on its display over three cycles; only 0 is off."""
    decoded = state({2: code}, model=5)

    assert decoded.status_key == key
    assert decoded.is_on is is_on
    assert decoded.is_igniting is igniting
    assert decoded.in_alarm is False


def test_a_board_must_name_its_off_codes() -> None:
    """A new board must not inherit the off codes of another."""
    with pytest.raises(TypeError, match="off_codes"):
        StoveModel(
            code=99,
            name="NEW",
            categories=(2,),
            writable=frozenset(),
            status_keys={},
            alarm_codes=frozenset(),
        )


@pytest.mark.parametrize(
    ("code", "key", "is_on", "is_igniting"),
    [
        (0, "off", False, False),
        (1, "waiting_start", True, True),
        (2, "ignition", True, True),
        (3, "unknown", True, False),
        (4, "unknown", True, False),
        (5, "working", True, False),
        (6, "unknown", True, False),
        (7, "final_cleaning", True, False),
        # Eco stop restarts by itself.
        (8, "eco_stop", True, False),
        (9, "unknown", True, False),
    ],
)
def test_ktr_hydro_status_table(
    code: int, key: str, is_on: bool, is_igniting: bool
) -> None:
    """Model 6 codes read on its remote over one cycle; only 0 is off."""
    decoded = state({2: code}, model=6)

    assert decoded.status_key == key
    assert decoded.is_on is is_on
    assert decoded.is_igniting is is_igniting
    assert decoded.in_alarm is False


@pytest.mark.parametrize(
    ("code", "key", "is_on", "is_igniting"),
    [
        (0, "off", False, False),
        # "Waiting restart": started again before final cleaning had ended.
        (1, "waiting_start", True, True),
        (2, "ignition", True, True),
        (3, "waiting_flame", True, True),
        (4, "flame_present", True, True),
        (5, "working", True, False),
        # Seen every 30 minutes while working, never on the remote.
        (6, "unknown", True, False),
        (7, "final_cleaning", True, False),
        (8, "unknown", True, False),
        (9, "unknown", True, False),
    ],
)
def test_air_touch_status_table(
    code: int, key: str, is_on: bool, is_igniting: bool
) -> None:
    """Model 1 codes read on its remote over two cycles; only 0 is off."""
    decoded = state({2: code}, model=1)

    assert decoded.status_key == key
    assert decoded.is_on is is_on
    assert decoded.is_igniting is is_igniting
    assert decoded.in_alarm is False


def test_ktr_hydro_temperatures() -> None:
    """Room from register 6 in whole degrees, water from register 1 in halves."""
    decoded = state({2: 5, 0: 0, 1: 91, 6: 21}, model=6)

    assert decoded.ambient_temperature == 21
    assert decoded.water_temperature == 45.5
    assert state({2: 5, 1: 0}, model=6).water_temperature is None


def test_stilo_has_no_ambient_temperature() -> None:
    """The page says register 0 in halves, as it does for KTR-AIR BLDC where it was wrong."""
    assert state({2: 5, 0: 43, 6: 21}, model=14).ambient_temperature is None


def test_ktr_air_ambient_temperature() -> None:
    """Room from register 6 in whole degrees, as read against the display."""
    assert state({2: 0, 0: 0, 6: 9}, model=5).ambient_temperature == 9
    assert state({2: 0, 0: 0, 6: 0}, model=5).ambient_temperature is None


def test_air_touch_ambient_temperature() -> None:
    """Room from register 6 in whole degrees, as read against the remote."""
    assert state({2: 0, 0: 0, 6: 18}, model=1).ambient_temperature == 18
    assert state({2: 0, 0: 0, 6: 0}, model=1).ambient_temperature is None


@pytest.mark.parametrize(
    ("model", "register", "value"),
    [
        (7, 50, 5),
        (7, 50, 41),
        (7, 51, 1),
        (7, 51, 5),
        (7, 73, 0),
        (7, 73, 9),
        (7, 74, 0),
        (7, 74, 20),
        (7, 184, 5),
        (7, 185, 41),
        (7, 59, 7),
        (7, 60, 0x23),
        (11, 49, 30),
        (11, 49, 81),
        (12, 50, 20),
        (8, 50, 41),
        (8, 51, 5),
        (8, 64, 0x99),
        (6, 50, 41),
        (6, 49, 81),
        (6, 64, 0x99),
        (14, 50, 5),
        (14, 50, 41),
        (14, 51, 1),
        (14, 51, 5),
        (14, 64, 0x99),
        (5, 50, 5),
        (5, 50, 41),
        (5, 51, 1),
        (5, 51, 5),
        (5, 64, 0x99),
        (1, 50, 5),
        (1, 50, 41),
        (1, 51, 1),
        (1, 51, 5),
        (1, 64, 0x99),
    ],
)
def test_valid_writes_pass(model: int, register: int, value: int) -> None:
    """The bounds are those of the vendor UI, both ends included."""
    validate_write(SUPPORTED_MODELS[model], register, value)


@pytest.mark.parametrize(
    ("register", "value", "minimum", "maximum"),
    [
        (50, 4, 5, 41),
        (50, 42, 5, 41),
        (51, 0, 1, 5),
        (51, 6, 1, 5),
        (73, 10, 0, 9),
        (74, 21, 0, 20),
        (184, 4, 5, 41),
        (60, 0x24, 0x00, 0x23),
    ],
)
def test_out_of_range_writes_are_refused(
    register: int, value: int, minimum: int, maximum: int
) -> None:
    """The error carries what the message needs."""
    with pytest.raises(ValueOutOfRangeError) as err:
        validate_write(SUPPORTED_MODELS[7], register, value)

    assert err.value.register == register
    assert err.value.value == value
    assert err.value.minimum == minimum
    assert err.value.maximum == maximum


@pytest.mark.parametrize(
    ("model", "register"),
    [
        (7, 49),
        (11, 184),
        (12, 184),
        (12, 49),
        (8, 73),
        (8, 74),
        (8, 184),
        # 0 MIN and 1 MAX on this board, not a level from 1 to 5.
        (6, 51),
        (6, 73),
        (6, 74),
        (6, 184),
        # Ducting registers of this board are not read on a stove yet.
        (14, 49),
        (14, 73),
        (14, 74),
        (14, 184),
        (14, 187),
        (5, 49),
        (5, 73),
        (5, 74),
        (5, 184),
        (5, 187),
        # No water circuit, comfort or ducting on the page for this board.
        (1, 49),
        (1, 73),
        (1, 74),
        (1, 184),
        (1, 187),
        (7, 0),
        (7, 2),
        (7, 999),
    ],
)
def test_registers_outside_the_table_are_refused(model: int, register: int) -> None:
    """Read-only, unknown and other-model registers cannot be written."""
    with pytest.raises(RegisterNotWritableError):
        validate_write(SUPPORTED_MODELS[model], register, 20)


def test_bcd_round_trip() -> None:
    """The clock registers hold two decimal digits in one byte."""
    assert to_bcd(0) == 0x00
    assert to_bcd(18) == 0x18
    assert to_bcd(59) == 0x59
    assert from_bcd(0x57) == 57
    for value in range(100):
        assert from_bcd(to_bcd(value)) == value


@pytest.mark.parametrize("value", [-1, 100])
def test_bcd_holds_two_digits_only(value: int) -> None:
    """Three digits do not fit."""
    with pytest.raises(ValueError, match="two decimal digits"):
        to_bcd(value)


def test_clock_encoding() -> None:
    """Tuesday 29 September 2026, 18:57."""
    assert encode_clock(datetime(2026, 9, 29, 18, 57)) == [
        (59, 2),
        (60, 0x18),
        (61, 0x57),
        (62, 0x29),
        (63, 0x09),
        (64, 0x26),
    ]


def test_sunday_is_day_seven() -> None:
    """The module counts Monday as 1 and Sunday as 7."""
    assert encode_clock(datetime(2026, 10, 4, 0, 0))[0] == (59, 7)
