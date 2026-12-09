"""Polling, locking, safety rules and commands."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util

from .api import WinetClient, WinetConnectionError, WinetError, WinetResponseError
from .const import (
    DEFAULT_SCAN_INTERVAL,
    DIAGNOSTIC_CATEGORIES,
    DOMAIN,
    FAST_REFRESH_STEPS,
    SLOW_REFRESH_INTERVAL,
)
from .models import (
    CATEGORY_DUCTING,
    CATEGORY_MAIN,
    KTR_REAR_FAN_REGISTERS,
    REG_ALARM,
    SLOT_COUNT,
    SUPPORTED_MODELS,
    InvalidPayloadError,
    RegisterNotWritableError,
    Schedule,
    ScheduleProgram,
    ScheduleValidationError,
    StoveModel,
    StoveState,
    ValueOutOfRangeError,
    encode_clock,
    read_model,
    validate_write,
)

_LOGGER = logging.getLogger(__name__)

type RavelliConfigEntry = ConfigEntry[RavelliCoordinator]


@dataclass(frozen=True, slots=True)
class RavelliData:
    """What one polling cycle knows about the stove."""

    state: StoveState
    system: dict[str, Any]
    # None while the schedule cannot be read.
    schedule: Schedule | None

    @property
    def schedule_enabled(self) -> bool | None:
        """Whether the stove follows its programs; None when unknown."""
        if self.schedule is None:
            return None
        model = SUPPORTED_MODELS.get(self.state.model)
        if (
            model is not None
            and not model.schedule_flag_verified
            and self.state.chrono != int(self.schedule.enabled)
        ):
            # Two flags of the module disagree: the programs may start it.
            return None
        return self.schedule.enabled


def _invalid(key: str, **placeholders: str) -> ServiceValidationError:
    """Build the error raised for an input that breaks a rule."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _failed(key: str) -> HomeAssistantError:
    """Build the error raised when the module does not do what was asked."""
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key)


def _check_slot(slot: int) -> None:
    if not 1 <= slot <= SLOT_COUNT:
        raise _invalid("schedule_slot_range")


class RavelliCoordinator(DataUpdateCoordinator[RavelliData]):
    """Owns every exchange with one module."""

    config_entry: RavelliConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: RavelliConfigEntry,
        client: WinetClient,
        model: StoveModel,
    ) -> None:
        """Set the polling interval from the options."""
        self._normal_interval = timedelta(
            seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=self._normal_interval,
        )
        self.client = client
        self.model = model
        # The module handles one request at a time.
        self._lock = asyncio.Lock()
        self._system: dict[str, Any] = {}
        self._schedule: Schedule | None = None
        self._slow_read_at: datetime | None = None
        self._slow_read_failed = False
        # Model code of the last register read; None before the first one.
        self._reported_model: int | None = None
        self._fast_steps: list[int] = []

    async def _async_update_data(self) -> RavelliData:
        try:
            async with self._lock:
                payloads = []
                for category in self.model.categories:
                    payload = await self.client.get_registers(category)
                    # Noted at each answer: a later category that fails
                    # must not hide a board change from the commands.
                    model = read_model(payload)
                    if model is not None and model != self.model.code:
                        self._reported_model = model
                        # Nothing may be read or written with the wrong table.
                        raise UpdateFailed(
                            f"The module reports stove model {model}, but "
                            f"this entry was set up for model "
                            f"{self.model.code} ({self.model.name}). "
                            "Reconfigure the entry"
                        )
                    payloads.append(payload)
                state = StoveState.from_payloads(payloads)
                # Only a whole poll of the right model clears a mismatch.
                self._reported_model = state.model
                now = dt_util.utcnow()
                if (
                    self._slow_read_at is None
                    or (now - self._slow_read_at).total_seconds()
                    >= SLOW_REFRESH_INTERVAL
                ):
                    self._slow_read_at = now
                    await self._async_slow_read()
        except WinetConnectionError as err:
            # Logged once at info level: a stove switched off at the wall is no error.
            raise UpdateFailedUnreachable(str(err)) from err
        except (WinetError, InvalidPayloadError) as err:
            raise UpdateFailed(str(err)) from err
        finally:
            self.update_interval = (
                timedelta(seconds=self._fast_steps.pop(0))
                if self._fast_steps
                else self._normal_interval
            )
        return RavelliData(state=state, system=self._system, schedule=self._schedule)

    async def _async_slow_read(self) -> None:
        """Read the system status and the schedule, apart from the registers.

        A failure only takes the schedule entities down; it is retried at the
        next slow read and logged once until it is over.
        """
        try:
            self._system = await self.client.get_status()
            self._schedule = Schedule.from_payload(await self.client.get_schedule())
        except (WinetError, InvalidPayloadError) as err:
            self._schedule = None
            if not self._slow_read_failed:
                self._slow_read_failed = True
                _LOGGER.warning("The schedule of the stove cannot be read: %s", err)
            return
        if self._slow_read_failed:
            self._slow_read_failed = False
            _LOGGER.info("The schedule of the stove can be read again")

    async def _async_read_schedule(self) -> Schedule:
        """Read the schedule for a command; an undecodable one stops it."""
        try:
            return Schedule.from_payload(await self.client.get_schedule())
        except InvalidPayloadError as err:
            raise _failed("schedule_unreadable") from err

    def _check_model(self, code: int | None) -> None:
        """Refuse a command while the module reports another model.

        A mismatch is kept until a whole poll reads the right model again.
        """
        if code is not None and code != self.model.code:
            self._reported_model = code
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="model_mismatch",
                translation_placeholders={
                    "model": str(code),
                    "expected": str(self.model.code),
                },
            )

    async def _async_command(self, command: Callable[[], Awaitable[None]]) -> None:
        """Run one command under the lock, then read the result back."""
        try:
            try:
                async with self._lock:
                    self._check_model(self._reported_model)
                    await command()
            except WinetConnectionError as err:
                raise _failed("cannot_connect") from err
            except (WinetResponseError, InvalidPayloadError) as err:
                raise _failed("command_refused") from err
        except HomeAssistantError:
            # The command may have changed part of the stove: show what it
            # holds now, schedule included, at the normal pace.
            self._slow_read_at = None
            await self.async_refresh()
            raise
        self._fast_steps = list(FAST_REFRESH_STEPS)
        await self.async_refresh()

    def _validate(self, register: int, value: int) -> None:
        """Refuse a register outside the model table or a value out of bounds."""
        try:
            validate_write(self.model, register, value)
        except RegisterNotWritableError as err:
            raise _invalid("register_not_writable", register=str(register)) from err
        except ValueOutOfRangeError as err:
            raise _invalid(
                "value_out_of_range",
                value=str(value),
                minimum=str(err.minimum),
                maximum=str(err.maximum),
            ) from err

    async def async_write_register(self, register: int, value: int) -> None:
        """Write one register of the model table."""
        self._validate(register, value)

        async def command() -> None:
            if register in KTR_REAR_FAN_REGISTERS.values():
                # Its meaning depends on register 175: read it again under
                # the lock, as the last poll may be older than the command.
                payload = await self.client.get_registers(CATEGORY_DUCTING)
                self._check_model(read_model(payload))
                state = StoveState.from_payloads([payload])
                if state.ducting_fan_register != register:
                    raise _invalid("ducting_setup_not_verified")
            else:
                await self._async_check_board()
            await self.client.set_register(register, value)

        await self._async_command(command)

    async def async_set_power(
        self, on: bool, target: tuple[int, int] | None = None
    ) -> None:
        """Turn the stove on or off, if its current state allows it.

        A thermostat set point (register, value) given with it is written
        under the same lock, after off and before on: no other order can come
        in between. A mode refused at the first read writes nothing; an on
        refused at the read after the target leaves the target written. The
        ducting check of registers 187 and 188 lives in async_write_register
        only: never pass those registers here.
        """
        if on and not self.model.off_verified:
            # No status code of this board was read as off: Home Assistant
            # cannot tell whether it is off. Off is always sent.
            raise _invalid("turn_on_not_verified")
        if target is not None:
            self._validate(*target)

        async def read_for_on() -> bool:
            """Read the stove: whether on must be sent, refused in alarm."""
            state = await self._async_read_main()
            if state.has_alarm:
                raise _invalid("turn_on_in_alarm")
            if state.raw(REG_ALARM) is None:
                # No proof that no alarm is active.
                raise _invalid("turn_on_alarm_unread")
            return not state.is_on

        async def command() -> None:
            if on:
                send = await read_for_on()
                if target is not None:
                    await self.client.set_register(*target)
                    # The stove may have changed during the write: an alarm
                    # or a start in between must still stop the on.
                    send = send and await read_for_on()
                if send:
                    await self.client.set_power(True)
                return
            state = await self._async_read_main()
            if state.is_igniting and state.flame == 0:
                raise _invalid("turn_off_during_ignition")
            # With an alarm reported, or no alarm register read to rule one
            # out, off is sent: it is the safe way.
            if state.status_key != "off" or state.raw(REG_ALARM) != 0:
                await self.client.set_power(False)
            if target is not None:
                await self.client.set_register(*target)

        await self._async_command(command)

    async def _async_read_main(self) -> StoveState:
        """Read the stove under the lock: the poll can be half a minute old."""
        payload = await self.client.get_registers(CATEGORY_MAIN)
        # The model first: another board may not hold this board's registers.
        self._check_model(read_model(payload))
        return StoveState.from_payloads([payload])

    async def _async_check_board(self) -> None:
        """Read the model under the lock before a write, as the poll is older.

        The model only: a missing status register must not stop a write that
        stops a program.
        """
        model = read_model(await self.client.get_registers(CATEGORY_MAIN))
        if model is None:
            raise InvalidPayloadError("the model code is missing")
        self._check_model(model)

    def _check_schedule_start(self) -> None:
        """Refuse what lets a program start a board not verified for it."""
        # With no known off code, or no known schedule flag, Home Assistant
        # cannot tell whether a program would start the stove.
        if not (self.model.off_verified and self.model.schedule_flag_verified):
            raise _invalid("schedule_not_verified")

    async def async_set_schedule_enabled(self, enabled: bool) -> None:
        """Change the global switch of the schedule."""
        if enabled:
            self._check_schedule_start()
        await self._async_change_schedule(
            lambda schedule: schedule.with_enabled(enabled)
        )

    async def async_set_program(self, slot: int, program: ScheduleProgram) -> None:
        """Store one program in a slot, 1 to 6."""
        self._check_schedule_start()
        _check_slot(slot)
        try:
            program.validate()
        except ScheduleValidationError as err:
            raise _invalid(f"schedule_{err.key}") from err
        await self._async_change_schedule(
            lambda schedule: schedule.with_program(slot, program)
        )

    async def async_delete_program(self, slot: int) -> None:
        """Free one slot, 1 to 6."""
        _check_slot(slot)

        async def command() -> None:
            await self._async_check_board()
            current = await self._async_read_schedule()
            if current.programs[slot - 1] is None:
                self._schedule = current
                return
            await self.client.delete_program(slot - 1)
            await self._async_verify_schedule(current.with_program(slot, None))

        await self._async_command(command)

    async def _async_change_schedule(
        self, change: Callable[[Schedule], Schedule]
    ) -> None:
        """Read the table, change it, write it and read it back."""

        async def command() -> None:
            await self._async_check_board()
            current = await self._async_read_schedule()
            wanted = change(current)
            await self.client.set_schedule(wanted.to_fields())
            await self._async_verify_schedule(wanted)

        await self._async_command(command)

    async def _async_verify_schedule(self, wanted: Schedule) -> None:
        stored = await self._async_read_schedule()
        self._schedule = stored
        if stored != wanted:
            raise _failed("schedule_mismatch")

    async def async_sync_clock(self) -> None:
        """Set the stove clock to the local time of Home Assistant."""

        async def command() -> None:
            await self._async_check_board()
            # Read once the lock is held: a diagnostics download can delay it.
            for register, value in encode_clock(dt_util.now()):
                validate_write(self.model, register, value)
                await self.client.set_register(register, value)

        await self._async_command(command)

    async def async_read_diagnostics(self) -> dict[str, Any]:
        """Read every register category, the status and the schedule.

        A request that fails gives the name of its error class in place of
        its answer; the message can hold the address of the module. The lock
        is taken for one request at a time, so a command waits for one
        request at most. When the module does not answer, the remaining
        requests are not sent and carry the same error class.
        """
        unreachable: str | None = None

        async def read(
            request: Callable[[], Awaitable[dict[str, Any]]],
        ) -> dict[str, Any] | str:
            nonlocal unreachable
            if unreachable is not None:
                return unreachable
            try:
                async with self._lock:
                    return await request()
            except WinetConnectionError as err:
                unreachable = type(err).__name__
                return unreachable
            except WinetError as err:
                return type(err).__name__

        categories = {
            str(category): await read(partial(self.client.get_registers, category))
            for category in range(DIAGNOSTIC_CATEGORIES)
        }
        return {
            "system": await read(self.client.get_status),
            "categories": categories,
            "schedule": await read(self.client.get_schedule),
        }
