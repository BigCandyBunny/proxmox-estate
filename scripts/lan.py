"""The estate's LAN prefix: a fact about this machine, never about the code.

The repo is public; the prefix is not. It lives in ~/.config/lan-prefix (first
three octets, one line), beside ~/.config/pve-token. LAN_PREFIX (or tofu's
TF_VAR_lan_prefix) overrides it -- which is how the tests run under 192.0.2
(RFC 5737). The last octet stays in the code: a VMID's last two digits are the
host octet, and that convention is the estate's design, not a secret.

There is no fallback. A missing prefix stops the script with what to do: a
guessed one would send ssh to an address that times out, or to the wrong host.

Author: Leif Naess
"""

from __future__ import annotations

import os
import re
from pathlib import Path

PREFIX_FILE = Path.home() / ".config" / "lan-prefix"
_THREE_OCTETS = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")


def lan_prefix() -> str:
    """The first three octets: LAN_PREFIX, else TF_VAR_lan_prefix, else PREFIX_FILE.

    TF_VAR_lan_prefix is tofu's override. Honouring it here keeps one override
    for both halves; otherwise new_vm.py would read specs through tofu under
    one prefix and compute conventions under another.
    """
    value = (
        os.environ.get("LAN_PREFIX", "").strip()
        or os.environ.get("TF_VAR_lan_prefix", "").strip()
    )
    if not value:
        try:
            value = PREFIX_FILE.read_text().strip()
        except FileNotFoundError:
            value = ""
    if not value:
        raise SystemExit(
            f"no LAN prefix: write the first three octets to {PREFIX_FILE} "
            "(e.g. `printf '192.0.2\\n' > ~/.config/lan-prefix`), or set LAN_PREFIX"
        )
    if not _THREE_OCTETS.fullmatch(value):
        raise SystemExit(
            f"LAN prefix {value!r} (from LAN_PREFIX or {PREFIX_FILE}) must be "
            "exactly three octets, like 192.0.2"
        )
    return value


def pve_node() -> str:
    """The single PVE node, as ssh reaches it: root at octet 11."""
    return f"root@{lan_prefix()}.11"
