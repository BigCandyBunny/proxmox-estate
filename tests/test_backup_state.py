"""Tests for the state-backup helper.

The logic worth testing is pure: naming a snapshot, recognising one we already
have, and deciding what to prune. The scp/ssh calls are a thin seam around them
and are exercised for real by running the script.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from backup_state import (
    already_backed_up,
    backup_name,
    parse_backup_name,
    select_prunable,
)


class TestBackupName:
    def test_encodes_timestamp_serial_and_digest(self) -> None:
        name = backup_name("20260801T141500Z", 42, "ab12cd34ef56")
        assert name == "tfstate-20260801T141500Z-s42-ab12cd34.json.gz"

    def test_digest_is_truncated_to_eight_chars(self) -> None:
        # Long enough to identify a snapshot, short enough to read in a listing.
        name = backup_name("20260801T141500Z", 1, "0123456789abcdef" * 4)
        assert "-01234567.json.gz" in name

    def test_round_trips_through_the_parser(self) -> None:
        name = backup_name("20260801T141500Z", 7, "deadbeefcafe")
        assert parse_backup_name(name) == ("20260801T141500Z", 7, "deadbeef")


class TestParseBackupName:
    def test_ignores_unrelated_files(self) -> None:
        assert parse_backup_name("README.md") is None
        assert parse_backup_name("vzdump-qemu-225-2026_08_01.vma.zst") is None

    def test_ignores_a_partial_upload(self) -> None:
        # An interrupted scp leaves a .part; it must never count as a backup.
        assert (
            parse_backup_name("tfstate-20260801T141500Z-s42-ab12cd34.json.gz.part")
            is None
        )


class TestAlreadyBackedUp:
    def test_true_when_the_digest_is_present(self) -> None:
        existing = [
            "tfstate-20260801T100000Z-s41-11111111.json.gz",
            "tfstate-20260801T141500Z-s42-ab12cd34.json.gz",
        ]
        assert already_backed_up(existing, "ab12cd34ef56") is True

    def test_false_when_the_digest_is_new(self) -> None:
        existing = ["tfstate-20260801T100000Z-s41-11111111.json.gz"]
        assert already_backed_up(existing, "ab12cd34ef56") is False

    def test_false_on_an_empty_share(self) -> None:
        assert already_backed_up([], "ab12cd34ef56") is False

    def test_a_reverted_state_is_recognised_not_re_uploaded(self) -> None:
        # Rolling back to an earlier state reproduces its digest. Matching on
        # content rather than serial means we do not store a third copy of it.
        existing = [
            "tfstate-20260801T100000Z-s41-aaaaaaaa.json.gz",
            "tfstate-20260801T141500Z-s42-bbbbbbbb.json.gz",
        ]
        assert already_backed_up(existing, "aaaaaaaa0000") is True


class TestSelectPrunable:
    def test_keeps_the_newest_n_by_timestamp(self) -> None:
        names = [
            "tfstate-20260801T100000Z-s41-11111111.json.gz",
            "tfstate-20260803T100000Z-s43-33333333.json.gz",
            "tfstate-20260802T100000Z-s42-22222222.json.gz",
        ]
        assert select_prunable(names, keep=2) == [
            "tfstate-20260801T100000Z-s41-11111111.json.gz"
        ]

    def test_prunes_nothing_when_under_the_limit(self) -> None:
        names = ["tfstate-20260801T100000Z-s41-11111111.json.gz"]
        assert select_prunable(names, keep=30) == []

    def test_ignores_files_it_does_not_recognise(self) -> None:
        # Never delete something we cannot parse — it is not ours. README.md must
        # neither be pruned nor counted towards `keep`.
        names = [
            "README.md",
            "tfstate-20260801T100000Z-s41-11111111.json.gz",
            "tfstate-20260802T100000Z-s42-22222222.json.gz",
        ]
        assert select_prunable(names, keep=1) == [
            "tfstate-20260801T100000Z-s41-11111111.json.gz"
        ]

    @pytest.mark.parametrize("keep", [0, -1])
    def test_keep_must_be_at_least_one(self, keep: int) -> None:
        # keep=0 would let a successful run leave zero backups — the one outcome
        # a backup script must never produce.
        with pytest.raises(ValueError, match="keep must be >= 1"):
            select_prunable([], keep=keep)
