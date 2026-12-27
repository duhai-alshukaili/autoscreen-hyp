from typer.testing import CliRunner

from autoscreen.cli import NOT_IMPLEMENTED_EXIT, app

runner = CliRunner()
COMMANDS = ["inventory", "screen", "import-review", "evaluate", "check-config"]
STUBS = ["screen", "import-review", "evaluate", "check-config"]


def test_help_lists_five_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in COMMANDS:
        assert cmd in result.output


def test_stubs_exit_not_implemented() -> None:
    args = {
        "screen": ["--route", "LECTURER_PREP", "--input", "x", "--register", "y"],
        "import-review": ["--run", "r", "--workbook", "w"],
        "evaluate": ["--run", "r", "--truth", "t"],
        "check-config": [],
    }
    for cmd in STUBS:
        result = runner.invoke(app, [cmd, *args[cmd]])
        assert result.exit_code == NOT_IMPLEMENTED_EXIT, cmd
