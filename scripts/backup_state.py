#!/usr/bin/env python3
"""Copy terraform.tfstate to the TrueNAS box.

The state file is the only record of which nine VMs OpenTofu owns. Lose it and
you re-import them all by hand — and until you do, `tofu apply` reads every VM as
absent and tries to CREATE them against VMIDs that already exist. `prevent_destroy`
does not help there: it guards deletion, not creation.

It is gitignored for good reason (it holds cipassword hashes and ssh keys in
clear), so the repo is not the backup. This puts a compressed, content-addressed
copy on the same TrueNAS box that already holds the vzdump archives — reached
through the PVE node, which is what mounts the NFS export.

Snapshots live beside `dump/`, not inside it, so Proxmox never mistakes them for
guest backups (`pvesm list proxmox_backup` does not show them).

Content-addressed: a run that changes nothing uploads nothing, so calling this
after every apply is cheap and idempotent.

    ./scripts/backup_state.py                 # after an apply
    ./scripts/backup_state.py --list          # what is on the NAS
    ./scripts/backup_state.py --keep 60
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from lan import pve_node

DEFAULT_DIR = "/mnt/pve/proxmox_backup/tofu-state"
DEFAULT_KEEP = 30
SSH_KEY = str(Path.home() / ".ssh" / "id_ed25519")

_NAME_RE = re.compile(r"^tfstate-(\d{8}T\d{6}Z)-s(\d+)-([0-9a-f]{8})\.json\.gz$")


def backup_name(ts: str, serial: int, digest: str) -> str:
    """Name a snapshot so a listing is self-describing and sortable."""
    return f"tfstate-{ts}-s{serial}-{digest[:8]}.json.gz"


def parse_backup_name(name: str) -> tuple[str, int, str] | None:
    """Inverse of backup_name. None for anything that is not ours.

    Deliberately strict: a `.part` from an interrupted upload must not parse, or
    a half-written file could be counted as a backup and a good one pruned.
    """
    m = _NAME_RE.match(name)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else None


def already_backed_up(existing: list[str], digest: str) -> bool:
    """True if this exact content is already on the NAS.

    Matching on content, not serial: reverting to an earlier state reproduces its
    digest, and storing a third identical copy would be noise.
    """
    return any(
        parsed[2] == digest[:8] for n in existing if (parsed := parse_backup_name(n))
    )


def select_prunable(names: list[str], keep: int) -> list[str]:
    """Snapshots to delete, oldest first. Unrecognised files are never returned."""
    if keep < 1:
        raise ValueError("keep must be >= 1: pruning to zero would leave no backup")
    ours = sorted(n for n in names if parse_backup_name(n))
    return ours[: max(0, len(ours) - keep)]


def _ssh(host: str, *args: str) -> str:
    result = subprocess.run(
        [
            "ssh",
            "-i",
            SSH_KEY,
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            host,
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,  # handled below, with a message that says the backup did not happen
    )
    if result.returncode != 0:
        raise SystemExit(
            f"ssh to {host} failed ({result.returncode}): {result.stderr.strip()}\n"
            "The state was NOT backed up. Fix the connection and re-run."
        )
    return result.stdout


def list_remote(host: str, directory: str) -> list[str]:
    out = _ssh(
        host, f"mkdir -p {directory} && chmod 700 {directory} && ls -1 {directory}"
    )
    return [line.strip() for line in out.splitlines() if line.strip()]


def backup(state_path: Path, host: str, directory: str, keep: int) -> int:
    if not state_path.exists():
        raise SystemExit(f"no state file at {state_path} — nothing to back up")

    raw = state_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        parsed = json.loads(raw)
        serial, lineage = int(parsed["serial"]), parsed.get("lineage", "?")
    except (json.JSONDecodeError, KeyError) as exc:
        raise SystemExit(f"{state_path} is not a valid tfstate: {exc}") from exc

    existing = list_remote(host, directory)
    if already_backed_up(existing, digest):
        print(f"state unchanged (serial {serial}, {digest[:8]}) — already on the NAS")
        return 0

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = backup_name(ts, serial, digest)

    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / name
        with gzip.open(local, "wb") as fh:
            fh.write(raw)
        # Upload to .part, then rename: an interrupted scp must never leave a
        # file that looks like a complete backup.
        remote_part = f"{directory}/{name}.part"
        subprocess.run(
            [
                "scp",
                "-q",
                "-i",
                SSH_KEY,
                "-o",
                "BatchMode=yes",
                str(local),
                f"{host}:{remote_part}",
            ],
            check=True,
        )
    _ssh(host, f"chmod 600 {remote_part} && mv {remote_part} {directory}/{name}")

    size = len(raw)
    print(f"backed up serial {serial} lineage {lineage[:8]} ({size:,} B) -> {name}")

    for old in select_prunable(list_remote(host, directory), keep):
        _ssh(host, f"rm -f {directory}/{old}")
        print(f"pruned {old}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--state",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "terraform.tfstate",
    )
    ap.add_argument(
        "--host",
        default=None,
        help="host that mounts the TrueNAS export (default: the PVE node)",
    )
    ap.add_argument("--dir", dest="directory", default=DEFAULT_DIR)
    ap.add_argument("--keep", type=int, default=DEFAULT_KEEP)
    ap.add_argument("--list", action="store_true", help="list snapshots and exit")
    args = ap.parse_args(argv)
    if args.host is None:
        args.host = pve_node()

    if args.list:
        # Parsed once and carried, rather than filtered on a parse and then
        # parsed again: the second call returns `tuple | None` to a caller that
        # unpacks it, which is true only because the filter already ran. pyright
        # was right to refuse it -- the invariant lived between two lines.
        snapshots = sorted(
            (name, fields)
            for name in list_remote(args.host, args.directory)
            if (fields := parse_backup_name(name))
        )
        if not snapshots:
            print("no snapshots on the NAS yet")
            return 0
        for name, (ts, serial, digest) in snapshots:
            print(f"{ts}  serial {serial:<5} {digest}  {name}")
        print(f"\n{len(snapshots)} snapshot(s) in {args.host}:{args.directory}")
        return 0

    if not shutil.which("scp"):
        raise SystemExit("scp not found")
    return backup(args.state, args.host, args.directory, args.keep)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
