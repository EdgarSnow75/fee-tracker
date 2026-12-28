import pytest

from fee_tracker.cli import main


def test_version_prints_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out == "0.1.0\n"
