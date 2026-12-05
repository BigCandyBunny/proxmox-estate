#!/usr/bin/env python3
"""Build a VM from its record in `vms.tf`, then prove the machine matches it.

The estate's rule is that `vms.tf` describes reality. Until now reality came
first: a VM was cloned by hand in the PVE UI, and its shape was then transcribed
into the record by reading `qm config` and iterating `tofu plan` until the diff
emptied. That order makes the record a chase, and it is how 423 spent an
afternoon unreachable — template 8003 clones arrive with NO `ipconfig0` at all,
which nothing in the old flow noticed until an ssh timed out.

This inverts it. Declare the VM in `local.vms` first, then:

    ./scripts/new_vm.py create fin --dry-run   # every qm command, run nothing
    ./scripts/new_vm.py create fin             # clone, converge, start, prove
    ./scripts/apply.sh                         # import + tag

`describe` goes the other way, for a machine that already exists:

    ./scripts/new_vm.py describe 423           # the local.vms entry, to paste

The spec is read from `tofu output -json vm_specs`, so there is exactly one
place a VM is described and it is the place `tofu plan` checks. Nothing here
writes HCL: rendering an entry is a print, and pasting it is a human's decision.

Stdlib only, and shebang-run — see CLAUDE.md §4. It is used at exactly the
moments a virtualenv may be missing or may be the thing that broke.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shlex
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

from lan import lan_prefix, pve_node

SSH_KEY = str(Path.home() / ".ssh" / "id_ed25519")
GOLDEN_TEMPLATE = 8003
BRIDGE = "vmbr0"
CLASS_PREFIXES = ("prod-", "dvlp-", "temp-")

# 314 GiB, the node's RAM. Only a fallback: the real figure is read from the
# node, because a hardware change must not be something this file has to know.
NODE_TOTAL_BYTES_FALLBACK = 314 * 1024**3

# Leave this much of the node uncommitted. Committed is not used — 55 GiB was
# genuinely in use at 280 GiB committed — but a build tool that ignores the
# ceiling entirely will cheerfully promise memory the node does not have.
RESERVE_GIB = 8

# Which generation a template's clones belong to. 8003 restores cloud-init on
# the Gen B hardware shape, which is what makes it its own era rather than more
# of Gen B.
TEMPLATE_GENERATION = {GOLDEN_TEMPLATE: "C"}

_DISK_RE = re.compile(r"^(scsi|sata|virtio|ide)\d+$")
_SIZE_RE = re.compile(r"size=([\d.]+)([GMT])")


# --------------------------------------------------------------------------
# Reading a machine: `qm config` -> the shape `local.vms` uses
# --------------------------------------------------------------------------


def _parse_kv(text: str) -> dict[str, str]:
    """Split `qm config` output into its key/value lines.

    Author: Leif Naess
    """
    out: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("#") or ": " not in line:
            continue
        key, _, value = line.partition(": ")
        out[key.strip()] = value.strip()
    return out


def _opts(value: str) -> dict[str, str]:
    """Read a PVE option string (`local-lvm:vm-1-disk-0,size=32G,ssd=1`).

    The leading segment has no `=` and is returned under the empty key, which
    is where a disk's datastore and volume live.

    Author: Leif Naess
    """
    out: dict[str, str] = {}
    for part in value.split(","):
        key, sep, val = part.partition("=")
        out[key.strip() if sep else ""] = val.strip() if sep else key.strip()
    return out


def _size_gib(value: str) -> float:
    """Disk size in GiB, as a float so a fractional disk stays visible.

    Rounding 104.5 to 104 here would hide the exact fact that kept `fin` out of
    Tofu for weeks. The refusal belongs in validate_spec, where it can be read.

    Author: Leif Naess
    """
    m = _SIZE_RE.search(value)
    if not m:
        return 0.0
    number, unit = float(m.group(1)), m.group(2)
    scale = {"M": 1 / 1024, "G": 1.0, "T": 1024.0}[unit]
    size = number * scale
    return int(size) if size.is_integer() else size


def _qemu_version(meta: str) -> tuple[int, int]:
    """The qemu version a VM was created under, from its `meta:` line."""
    m = re.search(r"creation-qemu=(\d+)\.(\d+)", meta or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def qm_config_to_spec(text: str, vm_id: int) -> dict:
    """Read `qm config` output into the shape `local.vms` uses.

    Args:
        text: Raw `qm config <vmid>` output.
        vm_id: The VMID, which the config itself does not carry.

    Returns:
        The machine's shape, plus two facts the model does not store but the
        build needs: `ip_config_present` and `cloud_init`.

    Author: Leif Naess
    """
    cfg = _parse_kv(text)

    disks: list[dict] = []
    iothread = False
    cloud_init = False
    cdrom = False
    for key, value in sorted(cfg.items()):
        if not _DISK_RE.match(key):
            continue
        if "-cloudinit" in value:
            cloud_init = True
            continue
        if "media=cdrom" in value or value.startswith("cdrom"):
            cdrom = True
            continue
        opt = _opts(value)
        datastore = opt.get("", "").partition(":")[0]
        disks.append(
            {
                "interface": key,
                "datastore_id": datastore,
                "size": _size_gib(value),
                "ssd": opt.get("ssd") == "1",
            }
        )
        iothread = iothread or opt.get("iothread") == "1"

    net = _opts(cfg.get("net0", ""))
    mac = next(
        (v for k, v in net.items() if k in ("virtio", "e1000", "vmxnet3")),
        "",
    )

    ip_config_present = "ipconfig0" in cfg
    ipv4: str | None = None
    if ip_config_present:
        address = _opts(cfg["ipconfig0"]).get("ip", "dhcp")
        ipv4 = None if address == "dhcp" else address

    keys = urllib.parse.unquote(cfg.get("sshkeys", ""))
    servers = [s for s in cfg.get("nameserver", "").split() if s]

    return {
        "vm_id": vm_id,
        "name": cfg.get("name", ""),
        "description": urllib.parse.unquote(cfg.get("description", "")),
        "cores": int(cfg.get("cores", 0)),
        "sockets": int(cfg.get("sockets", 0)),
        "memory": int(cfg.get("memory", 0)),
        "balloon": int(cfg["balloon"]) if "balloon" in cfg else None,
        "cpu_type": cfg.get("cpu", ""),
        "generation": _generation(cloud_init, _qemu_version(cfg.get("meta", ""))),
        "mac_address": mac,
        "ipv4": ipv4,
        "ip_config_present": ip_config_present,
        "cloud_init": cloud_init,
        "cdrom": cdrom,
        "claude_vm": "claude_vms" in cfg.get("tags", "").split(";"),
        "agent": cfg.get("agent", "0").startswith("1"),
        "firewall": net.get("firewall") == "1",
        "iothread": iothread,
        "numa": cfg.get("numa") == "1",
        "scsi_hw": cfg.get("scsihw", ""),
        "serial": "serial0" in cfg,
        "ssh_keys": [k for k in keys.splitlines() if k.strip()],
        "dns": {
            "domain": cfg.get("searchdomain"),
            "servers": servers,
        }
        if servers or cfg.get("searchdomain")
        else None,
        "disks": disks,
    }


def _generation(cloud_init: bool, qemu: tuple[int, int]) -> str:
    """Which build era a machine belongs to.

    Gen B is defined by having no cloud-init drive at all — that is its defect,
    not its date. Among the machines that do have one, the qemu version
    separates the Nov 2024 estate (9.x) from clones of template 8003 (10.1+).

    Author: Leif Naess
    """
    if not cloud_init:
        return "B"
    return "C" if qemu >= (10, 1) else "A"


# --------------------------------------------------------------------------
# Writing a record: the shape -> an HCL entry to paste into local.vms
# --------------------------------------------------------------------------


class Raw(str):
    """HCL to emit verbatim — a variable reference, not a string literal."""


def _hcl_value(value: object) -> str:
    """Render a Python value as HCL."""
    if isinstance(value, Raw):
        return str(value)
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_hcl_value(v) for v in value) + "]"
    if isinstance(value, dict):
        inner = ", ".join(f"{k} = {_hcl_value(v)}" for k, v in value.items())
        return "{ " + inner + " }"
    return json.dumps(str(value))


def _address_hcl(address: str | None) -> object:
    """An address under the estate prefix, as `"${local.lan_prefix}.N[/M]"`.

    vms.tf is public and the prefix is not, so the record names the variable,
    never the literal: static addresses and nameservers alike. An address
    outside the prefix renders as written.
    """
    if not address:
        return address
    prefix = lan_prefix() + "."
    if address.startswith(prefix):
        return Raw(f'"${{local.lan_prefix}}.{address[len(prefix) :]}"')
    return address


def _aligned(pairs: list[tuple[str, object]], indent: str = "      ") -> list[str]:
    """Render `key = value` lines with the `=` aligned, as vms.tf does."""
    if not pairs:
        return []
    width = max(len(k) for k, _ in pairs)
    return [f"{indent}{k:<{width}} = {_hcl_value(v)}" for k, v in pairs]


def spec_to_hcl(name: str, spec: dict) -> str:
    """Render a `local.vms` entry for a machine.

    The two groups are aligned separately, matching the file: the shape every
    VM has, then the overrides only some carry.

    Author: Leif Naess
    """
    core: list[tuple[str, object]] = [
        ("vm_id", spec["vm_id"]),
        ("description", spec["description"]),
        ("cores", spec["cores"]),
    ]
    if spec.get("sockets") not in (None, 2):
        core.append(("sockets", spec["sockets"]))
    core += [
        ("memory", spec["memory"]),
        ("cpu_type", spec["cpu_type"]),
        ("generation", spec["generation"]),
        ("mac_address", spec["mac_address"]),
        ("ipv4", _address_hcl(spec.get("ipv4"))),
    ]

    extra: list[tuple[str, object]] = [("claude_vm", bool(spec.get("claude_vm")))]
    # Only the fields that differ from what `generation` already implies, so a
    # rendered entry stays as small as the ones written by hand.
    defaults = {
        "agent": False,
        "cdrom": False,
        "scsi_hw": "virtio-scsi-pci"
        if spec["generation"] == "A"
        else ("virtio-scsi-single"),
        "iothread": spec["generation"] != "A",
        "numa": spec["generation"] == "A",
        "firewall": spec["generation"] != "A",
    }
    for field, default in defaults.items():
        if field in spec and spec[field] != default:
            extra.append((field, spec[field]))
    keys = spec.get("ssh_keys") or []
    if len(keys) == 2 and keys[0].endswith("root@pve"):
        # The 8003 pair: the builder's key beside leif's. Both are already
        # declared as variables, so the entry references them rather than
        # inlining two public keys into the record.
        extra.append(("ssh_keys", Raw("[var.pve_root_public_key, var.ssh_public_key]")))
    if spec.get("dns"):
        dns = dict(spec["dns"])
        dns["servers"] = [_address_hcl(s) for s in dns.get("servers") or []]
        extra.append(("dns", dns))

    lines = [f"    {name} = {{"]
    lines += _aligned(core)
    lines += _aligned(extra)
    lines.append("      disks = [")
    for disk in spec["disks"]:
        lines.append(
            "        { "
            f'interface = "{disk["interface"]}", '
            f'datastore_id = "{disk["datastore_id"]}", '
            f"size = {_hcl_value(disk['size'])}, "
            f"ssd = {_hcl_value(disk['ssd'])} }},"
        )
    lines.append("      ]")
    lines.append("    }")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# Refusing a spec that would build a machine the record cannot describe
# --------------------------------------------------------------------------


def guest_ipv4(agent_json: str) -> str | None:
    """The address the guest actually holds, per its own agent.

    Loopback is skipped: it is first in the agent's list, and a machine that
    only has 127.0.0.1 has no address at all.

    Author: Leif Naess
    """
    try:
        interfaces = json.loads(agent_json)
    except json.JSONDecodeError:
        return None
    for iface in interfaces:
        for entry in iface.get("ip-addresses") or []:
            address = entry.get("ip-address", "")
            if entry.get("ip-address-type") == "ipv4" and address != "127.0.0.1":
                return address
    return None


def address_check_scope(opnsense_checked: bool) -> str:
    """Say what the address checks did NOT cover, or nothing if they covered it.

    Two authorities are consulted before a build: the record, which knows the
    addresses it hands out, and a ping, which knows what is powered on at this
    instant. Neither is the authority on the LAN — OPNsense is. It holds the
    DHCP pool, the static mappings and the reservations, so an address that is
    free by both local checks can still be inside a pool and be leased to
    something else next week.

    There is no read-only API credential for it on this control node, so the
    check cannot run. It says so instead of letting a clean ping read as proof.

    Author: Leif Naess
    """
    if opnsense_checked:
        return ""
    return (
        "UNCHECKED: OPNsense (the gateway, .1) holds the DHCP pool and the static\n"
        "  mappings, and was not consulted — no read-only API credential is\n"
        "  configured here. A silent address is not proof of a free one: it may\n"
        "  sit inside the pool. Confirm in the OPNsense UI before you rely on it."
    )


def convention_address(vm_id: int) -> str:
    """The address the estate's convention assigns to a VMID.

    The last two digits of the VMID are the last octet — 420 -> .20, 229 ->
    .29. `outputs.tf` computes the Ansible inventory this way for EVERY host,
    whether or not the record declares a static address, so the convention
    address is claimed even by a DHCP guest.

    Author: Leif Naess
    """
    return f"{lan_prefix()}.{vm_id % 100}"


def claimed_addresses(specs: dict, exclude: str) -> dict[str, int]:
    """Every address the record hands out, by VMID.

    Both the declared address and the convention one, because the convention
    is what the inventory resolves and only two of nine entries declare an
    address at all. Reading declarations alone left seven VMs invisible to the
    collision check — which is how VMID 429 (%100 == 29) was built onto
    `prod` 229's address on 2026-08-22.

    Author: Leif Naess
    """
    claimed: dict[str, int] = {}
    for key, spec in specs.items():
        if key == exclude:
            continue
        claimed[convention_address(spec["vm_id"])] = spec["vm_id"]
        if spec.get("ipv4"):
            claimed[spec["ipv4"].split("/")[0]] = spec["vm_id"]
    return claimed


def validate_spec(
    name: str,
    spec: dict,
    live_vmids: list[int] | None,
    template: int = GOLDEN_TEMPLATE,
    claimed_ips: dict[str, int] | None = None,
) -> list[str]:
    """Every reason this spec must not be built. Empty means build it.

    Args:
        name: The `local.vms` key.
        spec: The intended shape.
        live_vmids: Every VMID on the node. **Not optional** — see below.
        template: The template that will be cloned.

    Returns:
        Human-readable problems, all of them, so one run fixes the spec once.

    Raises:
        ValueError: If `live_vmids` is None. "Could not check" and "checked,
            found nothing" must never be the same answer: the collision this
            guard exists to catch destroys a running machine.

    Author: Leif Naess
    """
    if live_vmids is None:
        raise ValueError(
            "the node's VMID list is unknown, so a collision cannot be ruled "
            "out — refusing rather than reporting a clean spec"
        )

    problems: list[str] = []
    vm_id = spec["vm_id"]

    if vm_id in live_vmids:
        problems.append(
            f"VMID {vm_id} already exists on the node, and {name!r} would "
            f"be built over it. That destroys the existing machine; "
            f"use --rebuild if that is the intent."
        )

    for disk in spec["disks"]:
        size = disk["size"]
        if math.floor(size) != size:
            problems.append(
                f"{disk['interface']} is {size} GiB — the provider types disk "
                f"size as a whole number of gigabytes and rejects a fraction."
            )

    ipv4 = spec.get("ipv4")
    if ipv4:
        address = ipv4.split("/")[0]
        octet = address.split(".")[-1]
        if int(octet) != vm_id % 100:
            problems.append(
                f"{ipv4} breaks the estate convention: {vm_id} must be "
                f".{vm_id % 100}, which is what the Ansible inventory computes."
            )
        # The convention makes an octet unique only WITHIN a hundred-block:
        # 229 and 429 both want .29. A free VMID is therefore not evidence of
        # a free address, and building on that assumption put a VM on a
        # production host's address on 2026-08-22.
        owner = (claimed_ips or {}).get(address)
        if owner is not None and owner != vm_id:
            problems.append(
                f"{address} is already VMID {owner}'s address in the record. "
                f"{vm_id} % 100 collides with it; pick a VMID whose last two "
                f"digits are a free octet."
            )

    if not spec["description"].startswith(CLASS_PREFIXES):
        problems.append(
            f"description {spec['description']!r} has no class prefix — one of "
            f"{', '.join(CLASS_PREFIXES)} — and class is read from it."
        )

    expected = TEMPLATE_GENERATION.get(template)
    if expected and spec["generation"] != expected:
        problems.append(
            f"generation {spec['generation']!r} but template {template} "
            f"produces {expected!r}; the record would carry a false build era."
        )

    return problems


def headroom_refusal(
    add_mb: int,
    committed_mb: int,
    arc_bytes: int,
    total_bytes: int,
    reserve_gib: int = RESERVE_GIB,
) -> str | None:
    """Refuse a VM the node cannot back, or None if it fits.

    Committed memory is not used memory, so this is a ceiling rather than a
    prediction. It exists because nothing else in the estate says no: the node
    stood at 280 GiB committed plus a 32 GiB ARC cap against 314 GiB of RAM on
    2026-08-22, and a second 32 GiB guest does not fit.

    Author: Leif Naess
    """
    gib = 1024**3
    after_gib = (committed_mb + add_mb) / 1024
    arc_gib = arc_bytes / gib
    total_gib = total_bytes / gib
    if after_gib + arc_gib <= total_gib - reserve_gib:
        return None
    return (
        f"{after_gib:.0f} GiB committed + {arc_gib:.0f} GiB ARC exceeds "
        f"{total_gib:.0f} GiB less a {reserve_gib} GiB reserve"
    )


# --------------------------------------------------------------------------
# Converging a fresh clone onto its spec
# --------------------------------------------------------------------------


def plan_commands(live: dict, spec: dict) -> list[str]:
    """The `qm` calls that turn `live` into `spec`. Pure, so --dry-run is real.

    An already-converged machine yields an empty list, which is what makes a
    second run safe and what `create` asserts after it builds.

    Raises:
        ValueError: On a disk that would have to shrink. Neither Proxmox nor
            ZFS can do it, and doing the other half would leave the machine
            neither shape.

    Author: Leif Naess
    """
    vm_id = spec["vm_id"]
    sets: list[str] = []
    cmds: list[str] = []

    def differs(field: str) -> bool:
        return field in spec and live.get(field) != spec[field]

    if differs("description"):
        sets.append(f"--description {shlex.quote(spec['description'])}")
    if differs("cores"):
        sets.append(f"--cores {spec['cores']}")
    if differs("sockets"):
        sets.append(f"--sockets {spec['sockets']}")
    if differs("memory"):
        sets.append(f"--memory {spec['memory']}")
    if live.get("balloon") != 0:
        # Ballooning off is the estate default since 2026-08-17; a clone of
        # 8003 arrives with no balloon line at all, which is not the same thing.
        sets.append("--balloon 0")
    if differs("agent"):
        sets.append(f"--agent {1 if spec['agent'] else 0}")

    if spec.get("mac_address") and live.get("mac_address") != spec["mac_address"]:
        firewall = 1 if spec.get("firewall", True) else 0
        sets.append(
            f"--net0 virtio={spec['mac_address']},bridge={BRIDGE},firewall={firewall}"
        )

    # An address is issued whenever the clone has none, even for dhcp: a
    # missing ipconfig0 is not a machine asking for an address, it is a machine
    # that will never have one.
    if not live.get("ip_config_present") or live.get("ipv4") != spec.get("ipv4"):
        if spec.get("ipv4"):
            sets.append(f"--ipconfig0 ip={spec['ipv4']},gw={lan_prefix()}.1")
        else:
            sets.append("--ipconfig0 ip=dhcp")

    dns = spec.get("dns")
    if dns and live.get("dns") != dns:
        if dns.get("servers"):
            sets.append(f"--nameserver {' '.join(dns['servers'])}")
        if dns.get("domain"):
            sets.append(f"--searchdomain {dns['domain']}")

    live_disks = {d["interface"]: d for d in live.get("disks", [])}
    for disk in spec["disks"]:
        current = live_disks.get(disk["interface"])
        if current is None:
            opts = f",ssd={1 if disk['ssd'] else 0}"
            if spec.get("iothread", spec["generation"] != "A"):
                opts += ",iothread=1"
            sets.append(
                f"--{disk['interface']} "
                f"{disk['datastore_id']}:{int(disk['size'])}{opts}"
            )
        elif current["size"] > disk["size"]:
            raise ValueError(
                f"{disk['interface']} is {current['size']} GiB and the spec "
                f"says {disk['size']} — a disk cannot shrink."
            )
        elif current["size"] < disk["size"]:
            cmds.append(
                f"qm disk resize {vm_id} {disk['interface']} {int(disk['size'])}G"
            )

    if sets:
        cmds.insert(0, f"qm set {vm_id} " + " ".join(sets))
    return cmds


def diff_spec(built: dict, spec: dict) -> list[str]:
    """Where the machine that was built disagrees with the record.

    This is the last thing `create` does. A build that reports success without
    it is the failure mode this whole script exists to remove: the shape looked
    right, and the mismatch surfaced later in a plan diff nobody was expecting.

    Author: Leif Naess
    """
    problems: list[str] = []
    for field in (
        "description",
        "cores",
        "sockets",
        "memory",
        "cpu_type",
        "mac_address",
        "ipv4",
        "generation",
        "agent",
    ):
        if field not in spec:
            continue
        if built.get(field) != spec[field]:
            problems.append(
                f"{field}: built {built.get(field)!r}, record says {spec[field]!r}"
            )

    if not built.get("ip_config_present"):
        problems.append(
            "no ipconfig0 on the machine — it has no address and cloud-init "
            "will never give it one"
        )

    # DHCP is the estate default, which makes this the check that matters:
    # `outputs.tf` computes ansible_host from the VMID whatever the record
    # says, so a guest that leased some other address is reachable AND wrong,
    # and Ansible would keep talking to an address nobody answers.
    actual = built.get("guest_ipv4")
    if actual:
        expected = convention_address(spec["vm_id"])
        if actual != expected:
            problems.append(
                f"the guest holds {actual}, but the convention and the Ansible "
                f"inventory both say {expected}. Add a static mapping in "
                f"OPNsense for {spec.get('mac_address')} -> {expected}."
            )

    built_disks = {d["interface"]: d for d in built.get("disks", [])}
    for disk in spec["disks"]:
        current = built_disks.get(disk["interface"])
        if current is None:
            problems.append(f"{disk['interface']}: missing")
        elif current["size"] != disk["size"]:
            problems.append(
                f"{disk['interface']}: built {current['size']} GiB, record "
                f"says {disk['size']} GiB"
            )
    return problems


# --------------------------------------------------------------------------
# The thin seam: talking to the node, and to tofu
# --------------------------------------------------------------------------


def _ssh(*args: str) -> str:
    """Run a command on the PVE node. A failure is fatal and says so."""
    result = subprocess.run(
        [
            "ssh",
            "-i",
            SSH_KEY,
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            pve_node(),
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"ssh to {pve_node()} failed ({result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout


def read_specs() -> dict:
    """Every VM the record describes, read from the record itself.

    Deliberately `tofu console` and not `tofu output`. Outputs are stored in
    STATE, so `tofu output vm_specs` returns the map as of the last apply — a
    VM declared five minutes ago would not be in it, and the build would
    silently use a stale spec or claim the name does not exist. `console`
    evaluates the configuration, which is where the intent actually lives.

    The `vm_specs` output still earns its place: it is what any other consumer
    reads once the record is applied. This is the pre-apply path.

    Author: Leif Naess
    """
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["tofu", "console"],
        cwd=repo,
        input="jsonencode(local.vms)\n",
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            "could not evaluate local.vms — is PROXMOX_VE_API_TOKEN set and "
            f"the configuration valid?\n{result.stderr.strip()}"
        )
    return json.loads(json.loads(result.stdout.strip()))


def live_vmids() -> list[int]:
    """Every VMID on the node, templates included."""
    out = _ssh("qm list --full 2>/dev/null || qm list")
    ids = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if parts and parts[0].isdigit():
            ids.append(int(parts[0]))
    if not ids:
        raise SystemExit(
            "`qm list` returned no VMIDs. That is not an empty node, it is a "
            "failed check — refusing to treat it as 'no collision'."
        )
    return ids


def node_memory() -> tuple[int, int, int]:
    """Committed guest memory (MiB), the ARC cap and total RAM (bytes)."""
    out = _ssh(
        "for v in $(qm list | awk 'NR>1 && $3!=\"stopped\" {print $1}'); do "
        "qm config $v | sed -n 's/^memory: //p'; done | paste -sd+ | bc; "
        "awk '/^c_max/{print $3}' /proc/spl/kstat/zfs/arcstats; "
        "awk '/^MemTotal/{print $2*1024}' /proc/meminfo"
    )
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    if len(lines) != 3:
        raise SystemExit(f"could not read the node's memory figures: {out!r}")
    return int(lines[0]), int(lines[1]), int(lines[2])


def address_answers(address: str) -> bool:
    """True if something already replies at this address.

    The record-side check knows what the record claims; this knows what the
    LAN actually holds — a hand-built host, a DHCP lease, anything nobody
    wrote down. A free VMID is not a free address, and only one of these two
    checks would have caught .29.

    Author: Leif Naess
    """
    probe = subprocess.run(
        [
            "ssh",
            "-i",
            SSH_KEY,
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            pve_node(),
            (
                f"if ping -c2 -W2 {shlex.quote(address)} >/dev/null 2>&1; "
                "then echo LIVE; else echo DEAD; fi"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return interpret_address_probe(probe.stdout)


def interpret_address_probe(stdout: str) -> bool:
    """Read the probe's answer, or refuse to invent one.

    `ping` exits non-zero for a silent address, so the exit code cannot carry
    the result — a broken ssh and a free address would be indistinguishable,
    and the free-looking one builds a second machine onto a live IP. The token
    is therefore explicit and anything else is an error.

    Author: Leif Naess
    """
    if "LIVE" in stdout:
        return True
    if "DEAD" in stdout:
        return False
    raise SystemExit(
        f"the address probe returned {stdout.strip()!r} — neither LIVE nor "
        "DEAD. That is a failed check, not a free address."
    )


def rotate_known_hosts(*hosts: str) -> None:
    """Drop stale host keys, and say so loudly when it cannot.

    A rebuilt VMID always presents a new host key. `ssh-keygen -R` refuses to
    touch the file if ANY line in it is malformed, and reports that on stderr
    while the build carries on — which is how a "successful" run was followed
    by a host-key error on 2026-08-22.

    Author: Leif Naess
    """
    for host in hosts:
        result = subprocess.run(
            ["ssh-keygen", "-R", host],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise SystemExit(
                f"ssh-keygen -R {host} failed: {result.stderr.strip()}\n"
                "The stale key is still there and ssh to the new machine will "
                "refuse. Fix ~/.ssh/known_hosts, then re-run."
            )


def wait_for(vm_id: int, address: str | None, timeout: int = 180) -> None:
    """Block until the guest agent answers, and ssh if there is an address."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        probe = subprocess.run(
            [
                "ssh",
                "-i",
                SSH_KEY,
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=5",
                pve_node(),
                f"qm agent {vm_id} ping",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            break
        time.sleep(5)
    else:
        raise SystemExit(
            f"the guest agent on {vm_id} never answered within {timeout}s. "
            "The machine is up but unconfigured; look at the serial console."
        )

    if not address:
        return
    host = address.split("/")[0]
    while time.time() < deadline:
        probe = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=accept-new",
                "-o",
                "ConnectTimeout=5",
                f"leif@{host}",
                "true",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            return
        time.sleep(5)
    raise SystemExit(f"{host} never accepted ssh within {timeout}s.")


# --------------------------------------------------------------------------
# The subcommands
# --------------------------------------------------------------------------


def cmd_describe(args: argparse.Namespace) -> int:
    """Print the `local.vms` entry for a machine that already exists."""
    spec = qm_config_to_spec(_ssh(f"qm config {args.vmid}"), args.vmid)
    name = spec["name"] or f"vm{args.vmid}"
    print(spec_to_hcl(name, spec), end="")
    if len(spec["ssh_keys"]) > 1:
        print(
            "\n# NOTE: this machine carries "
            f"{len(spec['ssh_keys'])} ssh keys. Set `ssh_keys` explicitly —\n"
            "# the model defaults to [var.ssh_public_key] alone.",
        )
    if not spec["ip_config_present"]:
        print("\n# WARNING: no ipconfig0 — this machine has no address.")
    return 0


def cmd_create(args: argparse.Namespace) -> int:
    """Build the VM the record describes, then prove the two agree."""
    specs = read_specs()
    if args.name not in specs:
        raise SystemExit(
            f"{args.name!r} is not in local.vms. Declare it in vms.tf first — "
            f"known: {', '.join(sorted(specs))}"
        )
    spec = specs[args.name]
    spec.setdefault("sockets", 2)
    vm_id = spec["vm_id"]

    existing = live_vmids()
    problems = validate_spec(
        args.name,
        spec,
        live_vmids=[v for v in existing if not (args.rebuild and v == vm_id)],
        template=args.template,
        claimed_ips=claimed_addresses(specs, exclude=args.name),
    )
    address = spec.get("ipv4")
    if address and not args.rebuild and address_answers(address.split("/")[0]):
        problems.append(
            f"{address.split('/')[0]} already answers on the LAN. Building "
            "this VM would put two machines on one address."
        )

    if problems:
        raise SystemExit(
            "the spec cannot be built:\n" + "\n".join(f"  - {p}" for p in problems)
        )

    scope = address_check_scope(opnsense_checked=False)
    if scope and address:
        print(scope)

    committed, arc, total = node_memory()
    refusal = headroom_refusal(spec["memory"], committed, arc, total)
    if refusal and not args.allow_overcommit:
        raise SystemExit(
            f"the node cannot back this VM: {refusal}.\n"
            "Pass --allow-overcommit to build it anyway."
        )
    if refusal:
        print(f"OVERCOMMITTING, as asked: {refusal}.")

    storage = spec["disks"][0]["datastore_id"]
    steps = [
        (
            f"qm clone {args.template} {vm_id} --name {shlex.quote(args.name)} "
            f"--description {shlex.quote(spec['description'])} --full 1 "
            f"--storage {storage}"
        )
    ]

    if args.rebuild and vm_id in existing:
        steps = _rebuild_steps(vm_id) + steps

    if args.dry_run:
        print("\n".join(f"  {s}" for s in steps))
        print("  # then, once the clone exists, the convergence:")
        # The template's shape, plus what `qm clone` itself sets — otherwise
        # the dry run lists commands the real run will not need to issue.
        fresh = qm_config_to_spec(_ssh(f"qm config {args.template}"), vm_id)
        fresh["ip_config_present"] = False
        fresh["name"] = args.name
        fresh["description"] = spec["description"]
        for cmd in plan_commands(fresh, spec):
            print(f"  {cmd}")
        print(f"  qm start {vm_id}")
        return 0

    for step in steps:
        print(f"── {step}")
        _ssh(step)

    live = qm_config_to_spec(_ssh(f"qm config {vm_id}"), vm_id)
    for cmd in plan_commands(live, spec):
        print(f"── {cmd}")
        _ssh(cmd)

    print(f"── qm start {vm_id}")
    _ssh(f"qm start {vm_id}")

    # Even a DHCP guest is expected at its convention address, so that is what
    # is waited for and what the known_hosts entry is rotated for.
    expected = address.split("/")[0] if address else convention_address(vm_id)
    rotate_known_hosts(expected, f"{args.name}.jrc")
    wait_for(vm_id, expected)

    built = qm_config_to_spec(_ssh(f"qm config {vm_id}"), vm_id)
    built["guest_ipv4"] = guest_ipv4(_ssh(f"qm agent {vm_id} network-get-interfaces"))
    mismatches = diff_spec(built, spec)
    if mismatches:
        print("\nBUILT, BUT IT DOES NOT MATCH THE RECORD:")
        for problem in mismatches:
            print(f"  - {problem}")
        print(
            "\nFix vms.tf or the machine before adopting it — `tofu apply` "
            "against a mismatch rewrites the live VM."
        )
        return 3

    print(f"\n{args.name} ({vm_id}) matches its record.")

    # Tofu's half stays a printed next step on purpose: `apply.sh` writes state,
    # and state is this repo's whole risk (CLAUDE.md §3). Ansible's half does
    # not -- it is idempotent, and leaving it to a human is what left 423 in
    # claude_vms with none of the standard on it.
    if spec.get("claude_vm") and not args.no_converge:
        code = run_converge(vm_id, ANSIBLE_DIR)
        if code != 0:
            return code
        print(f"\n{args.name} ({vm_id}) carries the standard and verifies clean.")
    elif spec.get("claude_vm"):
        print("\nNOT converged, as asked. Run:")
        print(f"  cd {ANSIBLE_DIR}")
        for cmd in converge_commands(vm_id):
            print(f"  {' '.join(cmd)}")

    print("\nNext:")
    print("  ./scripts/apply.sh                      # import + write the tags")
    return 0


#: Where the Ansible that owns runtime state lives, relative to this repo. Tofu
#: owns existence and shape; that split is deliberate (CLAUDE.md §1), and this
#: is the one place the two meet.
ANSIBLE_DIR = Path(__file__).resolve().parents[2] / "claude-vm-standard" / "ansible"

#: In order, and the order is the argument. provision-shell puts the shell
#: standard on the host, deploy puts the Claude standard on it, verify proves
#: both. A verify run before the deploy would pass on the state the deploy is
#: about to replace.
CONVERGE_PLAYBOOKS = (
    "provision-shell.yml",
    "deploy-claude-standard.yml",
    "verify.yml",
)


def converge_commands(vm_id: int) -> list[list[str]]:
    """The playbooks that make a fresh clone a member of the fleet.

    Args:
        vm_id: The VMID just built; `--limit` is derived from it.

    Returns:
        One argv list per playbook, in the order they must run.

    Author: Leif Naess
    """
    return [
        ["ansible-playbook", playbook, "--limit", f"vm-{vm_id}"]
        for playbook in CONVERGE_PLAYBOOKS
    ]


def _run_playbook(cmd: list[str], cwd: Path) -> int:
    """Run one playbook, streaming its output. Returns its exit code."""
    return subprocess.run(cmd, cwd=cwd, check=False).returncode


def run_converge(vm_id: int, ansible_dir: Path, runner=_run_playbook) -> int:
    """Converge a freshly built claude_vm, and stop at the first failure.

    This used to be three lines PRINTED at the end of a build, which made the
    standard something a human remembered to apply. `fin` (423) was built on
    2026-08-22 and reached 2026-08-24 with the fleet's guard hooks on it only
    because a deploy happened to run for other reasons. A machine that is in
    `claude_vms` and has none of the standard is exactly the silent half-state
    this repo's rules are written against.

    Stops at the first non-zero: a verify that ran after a failed deploy would
    report on a host nobody finished building, and its failure would name the
    wrong cause.

    Args:
        vm_id: The VMID to limit each play to.
        ansible_dir: The `claude-vm-standard/ansible` checkout to run from.
        runner: Seam for the tests; takes (argv, cwd) and returns an exit code.

    Returns:
        0 when every playbook passed, otherwise the failing playbook's code.

    Raises:
        SystemExit: The checkout or `ansible-playbook` is missing. Never a skip
            -- a create that quietly leaves the standard off the host is the
            absence-reads-as-success shape, and it would look like a clean build.

    Author: Leif Naess
    """
    if not ansible_dir.is_dir():
        raise SystemExit(
            f"cannot converge {vm_id}: {ansible_dir} is not there.\n"
            "Clone claude-vm-standard beside this repo, or pass --no-converge "
            "and run the three playbooks yourself."
        )

    for cmd in converge_commands(vm_id):
        print(f"\n── {' '.join(cmd)}")
        try:
            code = runner(cmd, ansible_dir)
        except FileNotFoundError as exc:
            raise SystemExit(
                f"cannot converge {vm_id}: ansible-playbook is not on PATH ({exc}).\n"
                "Install it, or pass --no-converge and run the playbooks yourself."
            ) from exc
        if code != 0:
            print(
                f"\n{cmd[1]} FAILED (exit {code}) on vm-{vm_id}. "
                "The remaining playbooks were not run: fix this one and re-run "
                f"them from {ansible_dir}."
            )
            return code
    return 0


def _rebuild_steps(vm_id: int) -> list[str]:
    """What must happen before a VMID can be reused, and what it destroys.

    Author: Leif Naess
    """
    config = _ssh(f"qm config {vm_id}")
    spec = qm_config_to_spec(config, vm_id)
    status = _ssh(f"qm status {vm_id}").strip()
    if "stopped" not in status:
        raise SystemExit(
            f"VMID {vm_id} is {status}. --rebuild will not stop a running "
            "machine for you: stop it deliberately, in a window you chose."
        )

    print(f"── --rebuild will DESTROY VMID {vm_id} ({spec['name']}):")
    for disk in spec["disks"]:
        print(f"     {disk['interface']}  {disk['datastore_id']}  {disk['size']} GiB")
    print("   a vzdump is taken first; the disks above do not survive.")
    return [
        f"vzdump {vm_id} --mode stop --compress zstd",
        f"qm destroy {vm_id}",
    ]


def main(argv: list[str]) -> int:
    """Author: Leif Naess"""
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="build the VM local.vms describes")
    create.add_argument("name", help="the local.vms key, e.g. fin")
    create.add_argument("--template", type=int, default=GOLDEN_TEMPLATE)
    create.add_argument(
        "--dry-run", action="store_true", help="print every command, run none"
    )
    create.add_argument(
        "--rebuild",
        action="store_true",
        help="destroy an existing VM on this VMID first (vzdump taken)",
    )
    create.add_argument("--allow-overcommit", action="store_true")
    create.add_argument(
        "--no-converge",
        action="store_true",
        help=(
            "build the VM but do not run the shell/Claude playbooks; "
            "prints them instead"
        ),
    )
    create.set_defaults(func=cmd_create)

    describe = sub.add_parser("describe", help="print a live VM's local.vms entry")
    describe.add_argument("vmid", type=int)
    describe.set_defaults(func=cmd_describe)

    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
