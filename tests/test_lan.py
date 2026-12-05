"""The LAN prefix comes from the machine, never from the code."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import lan


@pytest.fixture
def prefix_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "lan-prefix"
    monkeypatch.setattr(lan, "PREFIX_FILE", path)
    monkeypatch.delenv("LAN_PREFIX", raising=False)
    monkeypatch.delenv("TF_VAR_lan_prefix", raising=False)
    return path


def test_the_environment_overrides_the_file(prefix_file: Path, monkeypatch) -> None:
    prefix_file.write_text("198.51.100\n")
    monkeypatch.setenv("LAN_PREFIX", "192.0.2")
    assert lan.lan_prefix() == "192.0.2"


def test_tofus_override_counts_too(prefix_file: Path, monkeypatch) -> None:
    # One override for both halves: tofu reads TF_VAR_lan_prefix, so the
    # scripts must not silently keep using the file when only it is set.
    prefix_file.write_text("198.51.100\n")
    monkeypatch.setenv("TF_VAR_lan_prefix", "203.0.113")
    assert lan.lan_prefix() == "203.0.113"


def test_lan_prefix_wins_over_tofus(prefix_file: Path, monkeypatch) -> None:
    monkeypatch.setenv("TF_VAR_lan_prefix", "203.0.113")
    monkeypatch.setenv("LAN_PREFIX", "192.0.2")
    assert lan.lan_prefix() == "192.0.2"


def test_reads_the_file_and_strips_the_newline(prefix_file: Path) -> None:
    prefix_file.write_text("198.51.100\n")
    assert lan.lan_prefix() == "198.51.100"


def test_a_missing_file_stops_with_what_to_do(prefix_file: Path) -> None:
    with pytest.raises(SystemExit, match="lan-prefix"):
        lan.lan_prefix()


def test_an_empty_file_is_missing_not_an_empty_prefix(prefix_file: Path) -> None:
    prefix_file.write_text("\n")
    with pytest.raises(SystemExit, match="lan-prefix"):
        lan.lan_prefix()


@pytest.mark.parametrize("bad", ["192.0.2.0", "192.0.2.", "192.0", "lan", "192.0.2/24"])
def test_a_malformed_prefix_is_refused(prefix_file: Path, bad: str) -> None:
    # Three octets, nothing else: "192.0.2.0" would render as 192.0.2.0.23.
    prefix_file.write_text(bad)
    with pytest.raises(SystemExit, match="three octets"):
        lan.lan_prefix()


def test_the_pve_node_is_octet_11_as_root(monkeypatch) -> None:
    monkeypatch.setenv("LAN_PREFIX", "192.0.2")
    assert lan.pve_node() == "root@192.0.2.11"
