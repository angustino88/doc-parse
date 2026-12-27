"""The checks of what is on the CAN bus, and the command line that runs all checks."""

import json
import re
from xml.etree import ElementTree

import pytest
from test_compare import DEM, changed

from app.cli import main
from app.parsing.checks import _bits
from app.sample import sample_files, sample_zip


def put(folder, files):
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    return str(folder)


def moved(signal, position, size=8):
    """The files, with another place for one signal of BETA."""
    before = (
        rf"\d+(u, /\* bitPos_uo \*/\s+\d+u, /\* Handle Id: ComConf_ComSignal_{signal} \*/\s+)8,"
    )
    return changed(
        sample_files(), "Com_PBcfg.c",
        lambda t: re.sub(before, rf"{position}\g<1>{size},", t, count=1),
    )  # fmt: skip


def bits(text):
    return sum(1 << int(n) for n in text.split())


def test_the_places_of_a_signal():
    assert _bits(4, 1) == [bits("4")] * 3
    # Byte by byte: upwards, from the lowest bit into the byte before, from the highest one down
    assert _bits(12, 6) == [bits("12 13 14 15 16 17"), bits("12 13 14 15 0 1"),
                            bits("12 11 10 9 8 23")]  # fmt: skip
    # There is no byte before the first one
    assert _bits(4, 6) == [bits("4 5 6 7 8 9"), bits("4 3 2 1 0 15")]
    assert _bits(0, 512) == [(1 << 512) - 1]


@pytest.mark.parametrize(
    ("position", "size", "failed"),
    [
        (0, 8, ["bits"]),  # on top of the first signal
        (70, 8, ["fit"]),  # the message has 8 bytes
        (24, 8, []),
        # It hits another signal only if the bytes are counted from the front, and that is not sure
        (56, 12, []),
        (24, 65, ["fit"]),
    ],
)
def test_signals_in_their_message(tmp_path, capsys, position, size, failed):
    code = put(tmp_path, moved("EngineSpeed0_Sig1", position, size))
    out = tmp_path / "checks.xml"
    assert main(["check", code, "--variant", "beta", "--junit", str(out)]) == bool(failed)
    titles = {
        "bits": "No two signals of an I-PDU use the same bits",
        "fit": "Each signal fits into its CAN message",
    }
    suite = ElementTree.parse(out).getroot().find("testsuite")
    found = [case.get("name") for case in suite if case.find("failure") is not None]
    assert found == [titles[f] for f in failed] and suite.get("failures") == str(len(failed))
    assert ("EngineSpeed0_Sig1" in capsys.readouterr().out) == bool(failed)


def test_a_can_id_that_is_there_twice(tmp_path, capsys):
    # Messages with an even number are on the first controller, the others on the second one
    for other, wrong in (("0x302u", True), ("0x301u", False)):
        files = changed(
            sample_files(), "CanIf_PBcfg.c", lambda t, o=other: t.replace(f" {o},", " 0x300u,")
        )
        code = put(tmp_path / other, files)
        assert main(["check", code, "--variant", "BETA"]) == wrong
        assert ("0x300 on CanIfCtrlCfg_1 is received as" in capsys.readouterr().out) == wrong


def test_the_example_is_fine(tmp_path, capsys):
    archive = tmp_path / "code.zip"
    archive.write_bytes(sample_zip())
    assert main(["check", str(archive)]) == 0
    out = capsys.readouterr().out
    assert "ALPHA: 15 passed, 0 FAILED" in out and "BETA: 15 passed" in out


def test_export_and_compare_from_the_command_line(tmp_path, capsys):
    files = sample_files()
    old = put(tmp_path / "old", files)
    line = re.compile(r".*/\* SteeringAngle_Timeout_3 \*/")
    more = changed(
        files, DEM,
        lambda t: line.sub(lambda m: m[0].replace("(2&0xFu) << 22", "(9&0xFu) << 22"), t),
    )  # fmt: skip
    new = put(tmp_path / "new", more)
    before = {p: p.stat().st_mtime_ns for p in (tmp_path / "old").rglob("*")}
    report = tmp_path / "report.xlsx"
    compared = ["compare", old, new, "--variant", "beta"]
    assert main([*compared, "--out", str(report)]) == 0
    assert "Diagnostic events: 1 changed" in capsys.readouterr().out and report.stat().st_size
    assert main([*compared, "--fail-on-change"]) == 1
    assert main(["compare", old, old, "--variant", "beta", "--fail-on-change"]) == 0

    out = tmp_path / "can.json"
    assert main(["export", old, "--variant", "beta", "--module", "CanIf", "--out", str(out)]) == 0
    assert list(json.loads(out.read_bytes())["modules"]) == ["CanIf"]
    # The code is only read
    assert before == {p: p.stat().st_mtime_ns for p in (tmp_path / "old").rglob("*")}


def test_what_the_command_line_cannot_do(tmp_path, capsys):
    code = put(tmp_path / "code", sample_files())
    empty = put(tmp_path / "empty", {"main.c": b"int main;"})
    for arguments, reason in (
        (["check", str(tmp_path / "none")], "no folder and no archive"),
        (["check", empty], "no generated configuration"),
        (["export", code, "--out", str(tmp_path / "a.xlsx")], "ALPHA, BETA"),
        (["export", code, "--variant", "beta", "--out", str(tmp_path / "a.pdf")], ".docx"),
        (["export", code, "--variant", "beta", "--out", str(tmp_path / "no/a.xlsx")], "no folder"),
        (["compare", code, code, "--variant", "gamma"], "“gamma”"),
    ):
        assert main(arguments) == 2
        assert reason in capsys.readouterr().err
