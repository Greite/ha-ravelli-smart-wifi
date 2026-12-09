"""Tests that keep the documentation in step with the code."""

import json
from pathlib import Path
import re

import pytest

from custom_components.ravelli_smart_wifi.const import ISSUE_URL
from custom_components.ravelli_smart_wifi.models import SUPPORTED_MODELS
from custom_components.ravelli_smart_wifi.services import (
    SERVICE_DELETE_PROGRAM,
    SERVICE_SET_PROGRAM,
)

ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text()
CHECKLIST = (ROOT / "docs" / "hardware-verification.md").read_text()
ENGLISH = json.loads(
    (
        ROOT / "custom_components" / "ravelli_smart_wifi" / "translations" / "en.json"
    ).read_text()
)
PRIVATE_ADDRESS = re.compile(
    r"\b(10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)\b"
)


@pytest.mark.parametrize("model", [model.name for model in SUPPORTED_MODELS.values()])
def test_readme_lists_the_supported_models(model: str) -> None:
    """A reader must know whether the stove is supported before installing."""
    assert model in README


@pytest.mark.parametrize("action", [SERVICE_SET_PROGRAM, SERVICE_DELETE_PROGRAM])
def test_readme_documents_the_actions(action: str) -> None:
    """The actions have no entity; the README is where they are found."""
    assert f"ravelli_smart_wifi.{action}" in README


def test_readme_install_reaches_the_marketplace_and_hacs() -> None:
    """Home Assistant 2026.11 replaced HACS by the Marketplace; both paths stay documented."""
    manifest = json.loads(
        (
            ROOT / "custom_components" / "ravelli_smart_wifi" / "manifest.json"
        ).read_text()
    )

    assert "**Settings > Marketplace**" in README
    # HACS and the Marketplace refuse a release on an older Home Assistant.
    minimum = json.loads((ROOT / "hacs.json").read_text())["homeassistant"]
    # A beta pin names its release: 2026.12.0b2 reads 2026.12, 2026.12.3 stays.
    release = minimum.partition("b")[0].removesuffix(".0")
    assert f"needs Home Assistant {release} or later" in README
    # The hacs_repository link opens HACS before 2026.11 and the Marketplace after.
    assert (
        "redirect/hacs_repository/?owner=Greite&repository=ha-ravelli-smart-wifi"
        "&category=integration" in README
    )
    # The Marketplace sets up a first install without a restart only with a config flow.
    assert "set it up right away" in README
    assert manifest["config_flow"] is True


def test_readme_states_the_limits() -> None:
    """Unofficial, unauthenticated, and what is not verified."""
    assert "unofficial" in README.lower()
    assert "no authentication" in README.lower()
    assert "docs/hardware-verification.md" in README


@pytest.mark.parametrize("text", [README, CHECKLIST], ids=["readme", "checklist"])
def test_documentation_holds_no_private_address(text: str) -> None:
    """Examples use documentation addresses."""
    assert PRIVATE_ADDRESS.search(text) is None


def test_checklist_covers_the_open_points() -> None:
    """The points the spec lists as unverified."""
    for point in (
        "On and off",
        "Flue gas temperature",
        "Extractor speed",
        "Manual mode",
        "Schedule, names",
        "Schedule, write",
        "Schedule, switch",
        "Schedule, delete",
        "Clock",
        "DHCP hostname",
        "Answers to commands",
        "Diagnostics",
        "French interface",
        "Thermostat card",
        "Soak",
        "Schedule, switch with a foreign program",
    ):
        assert f"| {point} |" in CHECKLIST, point


def test_checklist_reads_names_before_writing() -> None:
    """The accented name test tells whether the write test is safe to run."""
    assert CHECKLIST.index("| Schedule, names |") < CHECKLIST.index(
        "| Schedule, write |"
    )


def test_readme_explains_debug_logging() -> None:
    """The checklist needs the raw answers of the module."""
    assert "custom_components.ravelli_smart_wifi: debug" in README


def test_troubleshooting_quotes_the_flow() -> None:
    """A user searches the README for the text the flow showed."""
    section = README.split("## Troubleshooting", 1)[1].split("\n#", 1)[0]
    rows = re.findall(r"^\| (.+?) \| .+ \|$", section, re.MULTILINE)
    messages = [row for row in rows if row not in ("Message", "---")]
    flow = {
        text.replace("{model}", "N").replace("{issue_url}", ISSUE_URL)
        for text in (
            *ENGLISH["config"]["error"].values(),
            *ENGLISH["config"]["abort"].values(),
        )
    }
    assert len(messages) == 3
    for message in messages:
        assert message in flow, message


def test_readme_describes_every_entity() -> None:
    """The table "What you get" and the state of the verification."""
    assert 'Binary sensor "Flame"' in README
    assert "7 to 41 °C" in README
    assert '"External thermostat"' in README
    assert (
        "| AIR-RDS | Verified on a real stove, reads and commands, firmware 0.51 |"
        in (README)
    )
    for board in ("HYDRO-RDS", "ECO-RDS"):
        assert f"| {board} | Written from the module's own web page, not tested" in (
            README
        )
    for board in ("HYDRO-RDS", "ECO-RDS"):
        row = next(
            line for line in README.splitlines() if line.startswith(f"| {board} |")
        )
        assert "the thermostat always shows on, turning on" in row, board
    assert "Only the code 0 counts as off" in README
    assert "no code was read as an ignition: off is always sent" in " ".join(
        README.split()
    )
    assert (
        "does not report the alarm register at all: turn the stove on from the"
        " stove itself" in " ".join(README.split())
    )
    # On needs register 3 read at zero at the command, not what the last poll
    # showed: a transient alarm value can be on screen and gone, or the reverse,
    # and a missing register refuses too.
    air_touch = next(
        line for line in README.splitlines() if line.startswith("| AIR-TOUCH |")
    )
    assert (
        "A fresh read must show alarm register 3 at zero before Home Assistant can"
        " turn the stove on, regardless of the displayed sensor" in air_touch
    )
    for wrong in ("refused while it shows", "refused only if"):
        assert wrong not in air_touch
    assert 'Sensor "Front fan"' in README
    assert (
        "only one setup was read so far, and on the others the sensor stays empty"
        in README
    )
    assert 'Select "Rear left fan"' in README
    assert "only on the two ducting setups it was read on" in README
    assert "on another setup it is not created" in README
    assert "No register for the rear right fan was identified" in README
    assert (
        "Flue gas temperature"
        not in README.split("## What you get")[1].split("\n## ")[0]
    )
    assert "revolutions per minute" in README


def test_readme_states_what_ktr_air_shows_and_what_is_not_verified() -> None:
    """Codes 6 and 10 of KTR-AIR have a name; the alarm keeps the stove on."""
    lines = README.splitlines()
    status = next(line for line in lines if line.startswith('| Sensor "Status" |'))
    assert (
        "On KTR-AIR: off, waiting to start, ignition, flame present, working,"
        " brazier cleaning" in status
    )
    assert "final cleaning, eco stop and alarm; the code 3 shows as unknown" in status
    board = next(line for line in lines if line.startswith("| KTR-AIR |"))
    assert "target, power and clock set from Home Assistant" in board
    assert "the thermostat stays on during an alarm" in board


def test_readme_says_what_the_hardware_sessions_showed() -> None:
    """The behaviours of the stove a user would otherwise report as bugs."""
    section = README.split("## What to know about the stove")[1].split("\n## ")[0]
    for text in (
        "restarts by itself",
        "Modulation",
        "Chargement excessif",
        "flue gas temperature is not available",
        "5 and 8",
        "code 255",
        "seconds",
    ):
        assert text in section, text


def test_readme_debug_logging_warns_about_free_text_and_probe_addresses() -> None:
    """The register answers are logged in full; the warning must name them."""
    section = README.split("### Debug logging")[1].split("\n## ")[0]
    for word in ("netatmo", "tsense"):
        assert word in section
