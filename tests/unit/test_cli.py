import pytest
from typer.testing import CliRunner

from autoscreen.cli import NOT_IMPLEMENTED_EXIT, app

runner = CliRunner()
SCREEN_ARGS = ["--route", "LECTURER_PREP", "--input", "x", "--register", "y"]
STUBS = {
    "inventory": SCREEN_ARGS,
    "screen": SCREEN_ARGS,
    "import-review": ["--run", "r", "--workbook", "w"],
    "check-config": [],
}


def test_help_lists_every_command() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in (*STUBS, "read", "evaluate"):
        assert cmd in result.output


@pytest.mark.parametrize("cmd", STUBS)
def test_stub_exits_not_implemented(cmd: str) -> None:
    result = runner.invoke(app, [cmd, *STUBS[cmd]])
    assert result.exit_code == NOT_IMPLEMENTED_EXIT
    assert "not implemented" in result.output


def test_unknown_route_refused() -> None:
    args = ["--route", "NOPE", "--input", "x", "--register", "y"]
    result = runner.invoke(app, ["screen", *args])
    assert result.exit_code != 0
    assert "not implemented" not in result.output
