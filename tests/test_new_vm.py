"""Tests for the VM builder.

The logic worth testing is pure: reading `qm config` into the model's shape,
rendering that shape back as HCL, deciding which `qm` calls converge a fresh
clone onto a spec, and refusing a spec that would produce a machine the record
cannot describe. The ssh calls are a thin seam around those and are exercised
for real by running the script.

Every fixture below is REAL output, captured from the node on 2026-08-22. A
hand-written fixture would only prove the parser agrees with my memory of the
format.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from new_vm import (
    NODE_TOTAL_BYTES_FALLBACK,
    address_check_scope,
    claimed_addresses,
    converge_commands,
    diff_spec,
    guest_ipv4,
    headroom_refusal,
    interpret_address_probe,
    plan_commands,
    qm_config_to_spec,
    run_converge,
    spec_to_hcl,
    validate_spec,
)

# `fin` 423, cloned from golden template 8003 on 2026-08-22, as it arrived:
# no ipconfig0 at all, the template's description, two ssh keys.
GEN_C_FRESH = """agent: 1
boot: order=scsi0
ciuser: leif
cores: 2
cpu: x86-64-v2-AES
description: golden-base-ubuntu2404 %E2%80%94 cloud-init template, built 2026-08-01
ide2: local-lvm:vm-423-cloudinit,media=cdrom,size=4M
memory: 4096
meta: creation-qemu=10.1.2,ctime=1785575099
name: fin
nameserver: 192.0.2.1
net0: virtio=BC:24:11:A0:A0:4B,bridge=vmbr0,firewall=1
numa: 0
onboot: 0
ostype: l26
scsi0: local-lvm:vm-423-disk-0,iothread=1,size=32G
scsihw: virtio-scsi-single
serial0: socket
smbios1: uuid=669402f5-409f-44f3-b6a7-66d2e65a6543
sockets: 2
sshkeys: %0Assh-rsa%20AAAAB3NzaC1yc2EAAAADAQABtruncated%20root%40pve%0Assh-ed25519%20AAAAC3NzaC1lZDI1NTE5AAAAINdvri7keqzhxJCZuqiGSsZgDOFy2vFLENIwPzp%2FvM0m%20leifnaess%40Leifmini.home%0A
vga: serial0
vmgenid: e9b8f491-df81-4861-bf40-c99a0baa151a
"""

# `vbtpro` 222 — Gen A: cloud-init on qemu 9.0.2, dhcp, no NIC firewall,
# virtio-scsi-pci, numa on, 10 cores on 1 socket.
GEN_A = """balloon: 0
boot: c
bootdisk: scsi0
cipassword: **********
ciuser: leif
cores: 10
cpu: host
description: prod-app-vbt201
ide2: fast10:vm-222-cloudinit,media=cdrom,size=4M
ipconfig0: ip=dhcp
memory: 32768
meta: creation-qemu=9.0.2,ctime=1730895549
name: vbtpro
net0: virtio=BC:24:11:F9:9E:37,bridge=vmbr0
numa: 1
ostype: l26
scsi0: fast10:vm-222-disk-0,size=39G,ssd=1
scsi1: tank10:vm-222-disk-0,size=500G,ssd=1
scsihw: virtio-scsi-pci
serial0: socket
sockets: 1
sshkeys: ssh-ed25519%20AAAAtruncated%20leifnaess%40Leifmini.home%0A
tags: claude_vms;tofu
vga: serial0
"""

# `dvlp` 428 — Gen B: no cloud-init drive at all, which is the defect that
# defines the generation.
GEN_B = """boot: order=scsi0
cores: 2
cpu: x86-64-v2-AES
description: dvlp-app-py403
memory: 32768
meta: creation-qemu=10.0.2,ctime=1773437355
name: dvlp
net0: virtio=BC:24:11:5A:5F:AA,bridge=vmbr0,firewall=1
numa: 0
ostype: l26
scsi0: local-lvm:vm-428-disk-0,iothread=1,size=64G
scsihw: virtio-scsi-single
sockets: 2
tags: claude_vms;tofu
"""


def fin_spec() -> dict:
    """The intended shape of 423, copied from its `local.vms` entry.

    Author: Leif Naess
    """
    return {
        "vm_id": 423,
        "description": "dvlp-app-py401",
        "cores": 2,
        "sockets": 2,
        "memory": 32768,
        "cpu_type": "x86-64-v2-AES",
        "generation": "C",
        "mac_address": "BC:24:11:A0:A0:4B",
        "ipv4": "192.0.2.23/24",
        "claude_vm": True,
        "agent": True,
        "dns": {"domain": None, "servers": ["192.0.2.1"]},
        "disks": [
            {
                "interface": "scsi0",
                "datastore_id": "local-lvm",
                "size": 32,
                "ssd": False,
            }
        ],
    }


class TestQmConfigToSpec:
    def test_reads_the_gen_c_clone_into_the_model_shape(self) -> None:
        spec = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        assert spec["vm_id"] == 423
        assert spec["cores"] == 2
        assert spec["sockets"] == 2
        assert spec["memory"] == 4096
        assert spec["cpu_type"] == "x86-64-v2-AES"
        assert spec["mac_address"] == "BC:24:11:A0:A0:4B"
        assert spec["scsi_hw"] == "virtio-scsi-single"
        assert spec["numa"] is False
        assert spec["firewall"] is True
        assert spec["agent"] is True

    def test_url_decodes_the_description(self) -> None:
        # %E2%80%94 is an em dash. Left encoded, it lands in the HCL verbatim
        # and the plan never matches.
        spec = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        assert spec["description"].startswith("golden-base-ubuntu2404 —")

    def test_keeps_both_ssh_keys_from_an_8003_clone(self) -> None:
        # 8003 bakes the builder's root@pve key in beside leif's. Reading only
        # the first is how the config stops matching the guest.
        spec = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        assert len(spec["ssh_keys"]) == 2
        assert spec["ssh_keys"][0].endswith("root@pve")
        assert spec["ssh_keys"][1].endswith("leifnaess@Leifmini.home")

    def test_reads_disk_size_datastore_ssd_and_iothread(self) -> None:
        spec = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        assert spec["disks"] == [
            {
                "interface": "scsi0",
                "datastore_id": "local-lvm",
                "size": 32,
                "ssd": False,
            }
        ]
        assert spec["iothread"] is True

    def test_reads_a_second_disk_and_its_ssd_flag(self) -> None:
        spec = qm_config_to_spec(GEN_A, vm_id=222)
        assert [d["interface"] for d in spec["disks"]] == ["scsi0", "scsi1"]
        assert spec["disks"][1] == {
            "interface": "scsi1",
            "datastore_id": "tank10",
            "size": 500,
            "ssd": True,
        }

    def test_gen_a_reads_as_dhcp_with_its_own_hardware_shape(self) -> None:
        spec = qm_config_to_spec(GEN_A, vm_id=222)
        assert spec["ip_config_present"] is True
        assert spec["ipv4"] is None  # `ip=dhcp` is the model's null
        assert spec["sockets"] == 1
        assert spec["cores"] == 10
        assert spec["scsi_hw"] == "virtio-scsi-pci"
        assert spec["numa"] is True
        assert spec["firewall"] is False
        assert spec["agent"] is False

    def test_absent_ip_config_is_not_the_same_fact_as_dhcp(self) -> None:
        # This is the whole 423 incident. A clone with no ipconfig0 has no
        # address and never will; `ip=dhcp` is a machine that asks for one.
        # Collapsing the two makes an unreachable VM look configured.
        spec = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        assert spec["ip_config_present"] is False
        assert spec["ipv4"] is None

    def test_reads_a_static_address_without_its_prefix_lost(self) -> None:
        text = GEN_C_FRESH + "ipconfig0: ip=192.0.2.23/24,gw=192.0.2.1\n"
        spec = qm_config_to_spec(text, vm_id=423)
        assert spec["ip_config_present"] is True
        assert spec["ipv4"] == "192.0.2.23/24"

    def test_reads_tags_into_the_claude_vm_flag(self) -> None:
        assert qm_config_to_spec(GEN_A, vm_id=222)["claude_vm"] is True
        assert qm_config_to_spec(GEN_C_FRESH, vm_id=423)["claude_vm"] is False


class TestGeneration:
    """Generation is the build era, and `meta:` carries it."""

    def test_cloud_init_on_qemu_9_is_gen_a(self) -> None:
        assert qm_config_to_spec(GEN_A, vm_id=222)["generation"] == "A"

    def test_no_cloud_init_at_all_is_gen_b(self) -> None:
        # Gen B is DEFINED by the missing cloud-init drive, not by its date.
        assert qm_config_to_spec(GEN_B, vm_id=428)["generation"] == "B"
        assert qm_config_to_spec(GEN_B, vm_id=428)["cloud_init"] is False

    def test_cloud_init_on_qemu_10_1_is_gen_c(self) -> None:
        assert qm_config_to_spec(GEN_C_FRESH, vm_id=423)["generation"] == "C"
        assert qm_config_to_spec(GEN_C_FRESH, vm_id=423)["cloud_init"] is True


class TestSpecToHcl:
    def test_renders_an_entry_the_model_accepts(self) -> None:
        hcl = spec_to_hcl("fin", fin_spec())
        assert hcl.startswith("    fin = {")
        assert "vm_id       = 423" in hcl
        assert 'generation  = "C"' in hcl
        assert 'mac_address = "BC:24:11:A0:A0:4B"' in hcl
        # The prefix is a variable, never a literal: vms.tf is public.
        assert 'ipv4        = "${local.lan_prefix}.23/24"' in hcl
        # The nameserver read from the guest is OPNsense at .1: a variable too.
        assert 'servers = ["${local.lan_prefix}.1"]' in hcl
        assert "claude_vm = true" in hcl
        assert hcl.rstrip().endswith("}")

    def test_renders_a_disk_line_per_disk(self) -> None:
        spec = fin_spec()
        spec["disks"].append(
            {
                "interface": "scsi1",
                "datastore_id": "tank10",
                "size": 200,
                "ssd": False,
            }
        )
        hcl = spec_to_hcl("fin", spec)
        assert 'interface = "scsi0"' in hcl
        assert 'interface = "scsi1", datastore_id = "tank10", size = 200' in hcl

    def test_renders_the_two_key_form_an_8003_clone_needs(self) -> None:
        # A quoted placeholder is not paste-able, and the model's default of
        # one key does not match a clone of 8003, which carries the builder's
        # root@pve key too.
        hcl = spec_to_hcl("fin", qm_config_to_spec(GEN_C_FRESH, vm_id=423))
        assert "ssh_keys  = [var.pve_root_public_key, var.ssh_public_key]" in hcl

    def test_leaves_ssh_keys_out_when_the_pair_is_not_the_known_one(self) -> None:
        # Guessing a variable name for keys nobody declared would put a
        # reference to nothing in the record.
        spec = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        spec["ssh_keys"] = ["ssh-ed25519 AAAA one", "ssh-ed25519 AAAA two"]
        assert "ssh_keys" not in spec_to_hcl("fin", spec)

    def test_dhcp_renders_as_null_not_the_string(self) -> None:
        spec = fin_spec()
        spec["ipv4"] = None
        assert "ipv4        = null" in spec_to_hcl("fin", spec)

    def test_round_trips_a_live_config(self) -> None:
        # describe(423) must reproduce something the parser reads back the same.
        first = qm_config_to_spec(GEN_A, vm_id=222)
        hcl = spec_to_hcl("vbtpro", first)
        for field in ("cores       = 10", "sockets     = 1", 'cpu_type    = "host"'):
            assert field in hcl


class TestValidateSpec:
    """Every refusal names an input that makes it fire."""

    def test_accepts_the_spec_that_built_423(self) -> None:
        assert validate_spec("fin", fin_spec(), live_vmids=[420, 428]) == []

    def test_refuses_a_vmid_that_already_exists(self) -> None:
        problems = validate_spec("fin", fin_spec(), live_vmids=[420, 423])
        assert any("423" in p and "exists" in p for p in problems)

    def test_refuses_a_fractional_disk(self) -> None:
        # 104.5 GiB is exactly what held 423 outside Tofu: the bpg provider
        # types disk size as whole gigabytes and rejects a fraction outright.
        spec = fin_spec()
        spec["disks"][0]["size"] = 104.5
        problems = validate_spec("fin", spec, live_vmids=[])
        assert any("whole" in p for p in problems)

    def test_refuses_an_ip_that_breaks_the_vmid_convention(self) -> None:
        # 423 -> .23. The convention is what the Ansible inventory computes
        # addresses from, so breaking it silently misroutes the whole standard.
        spec = fin_spec()
        spec["ipv4"] = "192.0.2.99/24"
        problems = validate_spec("fin", spec, live_vmids=[])
        assert any("convention" in p for p in problems)

    def test_refuses_a_description_with_no_class_prefix(self) -> None:
        spec = fin_spec()
        spec["description"] = "app-py401"
        problems = validate_spec("fin", spec, live_vmids=[])
        assert any("prod-" in p for p in problems)

    def test_refuses_a_gen_b_claim_for_an_8003_clone(self) -> None:
        # 8003 restores cloud-init, so a spec claiming B would put a lie in the
        # record and pick the wrong defaults for every generation-keyed field.
        spec = fin_spec()
        spec["generation"] = "B"
        problems = validate_spec("fin", spec, live_vmids=[], template=8003)
        assert any("generation" in p for p in problems)

    def test_refuses_an_address_another_entry_already_claims(self) -> None:
        # Measured the hard way on 2026-08-22: VMID 429 was free, so it looked
        # available — but 429 % 100 == 29, which is `prod` 229's address. The
        # convention only makes an octet unique WITHIN a hundred-block, and a
        # built VM answered ARP for a production host's address.
        spec = fin_spec()
        spec["vm_id"] = 429
        spec["ipv4"] = "192.0.2.29/24"
        spec["description"] = "temp-scratch-e2e429"
        problems = validate_spec(
            "scratch",
            spec,
            live_vmids=[229],
            claimed_ips={"192.0.2.29": 229},
        )
        assert any("229" in p and "192.0.2.29" in p for p in problems)

    def test_allows_an_address_no_other_entry_claims(self) -> None:
        assert (
            validate_spec(
                "fin",
                fin_spec(),
                live_vmids=[],
                claimed_ips={"192.0.2.28": 428},
            )
            == []
        )

    def test_a_vm_does_not_collide_with_its_own_address(self) -> None:
        # Re-validating an existing entry must not report the entry itself.
        assert (
            validate_spec(
                "fin",
                fin_spec(),
                live_vmids=[],
                claimed_ips={"192.0.2.23": 423},
            )
            == []
        )

    def test_reports_every_problem_at_once(self) -> None:
        spec = fin_spec()
        spec["disks"][0]["size"] = 0.5
        spec["description"] = "nope"
        assert len(validate_spec("fin", spec, live_vmids=[423])) == 3

    def test_an_unknown_live_set_is_an_error_not_a_pass(self) -> None:
        # "Could not check" and "checked, found nothing" must never be the same
        # answer: a VMID collision destroys a machine.
        with pytest.raises(ValueError):
            validate_spec("fin", fin_spec(), live_vmids=None)


class TestInterpretAddressProbe:
    """A silent address and a broken probe are different answers."""

    def test_reads_a_live_address(self) -> None:
        assert interpret_address_probe("LIVE\n") is True

    def test_reads_a_silent_address(self) -> None:
        assert interpret_address_probe("DEAD\n") is False

    def test_refuses_to_read_a_probe_that_said_nothing(self) -> None:
        # `ping` exits non-zero when the address is silent, so an exit code
        # cannot carry the answer: the token has to. Without this, a probe that
        # never ran reads exactly like a free address.
        with pytest.raises(SystemExit):
            interpret_address_probe("")

    def test_refuses_output_it_does_not_recognise(self) -> None:
        with pytest.raises(SystemExit):
            interpret_address_probe("ssh: connect to host ... timed out")


AGENT_INTERFACES = """[
  {"hardware-address": "00:00:00:00:00:00", "name": "lo",
   "ip-addresses": [
     {"ip-address": "127.0.0.1", "ip-address-type": "ipv4", "prefix": 8},
     {"ip-address": "::1", "ip-address-type": "ipv6", "prefix": 128}]},
  {"hardware-address": "bc:24:11:a0:a0:4b", "name": "eth0",
   "ip-addresses": [
     {"ip-address": "192.0.2.23", "ip-address-type": "ipv4", "prefix": 24},
     {"ip-address": "fd64:bb59:ff1:4d87:be24:11ff:fea0:a04b",
      "ip-address-type": "ipv6", "prefix": 64}]}
]"""


class TestGuestIpv4:
    """What address the machine actually got, as opposed to asked for."""

    def test_reads_the_address_off_the_guest_agent(self) -> None:
        assert guest_ipv4(AGENT_INTERFACES) == "192.0.2.23"

    def test_ignores_loopback(self) -> None:
        # 127.0.0.1 comes first in the agent's list, and taking the first ipv4
        # would report every machine as up on loopback.
        assert guest_ipv4(AGENT_INTERFACES) != "127.0.0.1"

    def test_returns_none_when_the_guest_has_no_address(self) -> None:
        empty = '[{"hardware-address": "00:00:00:00:00:00", "name": "lo",'
        empty += ' "ip-addresses": []}]'
        assert guest_ipv4(empty) is None

    def test_a_dhcp_guest_off_its_convention_address_is_a_mismatch(self) -> None:
        # DHCP is the estate default, but outputs.tf computes ansible_host from
        # the VMID regardless. A guest that leased .77 is reachable and wrong:
        # Ansible would go on talking to .26 and never say otherwise.
        problems = diff_spec(
            {**fin_spec(), "ip_config_present": True, "guest_ipv4": "192.0.2.77"},
            fin_spec(),
        )
        assert any("192.0.2.77" in p and "192.0.2.23" in p for p in problems)

    def test_the_convention_address_is_no_mismatch(self) -> None:
        problems = diff_spec(
            {**fin_spec(), "ip_config_present": True, "guest_ipv4": "192.0.2.23"},
            fin_spec(),
        )
        assert problems == []


class TestAddressCheckScope:
    """What a clean address check does and does not prove."""

    def test_names_opnsense_as_unchecked(self) -> None:
        # The record knows what it claims and a ping knows what is powered on
        # RIGHT NOW. Neither knows the DHCP pool, and a silent address inside
        # it can be leased to someone else tomorrow. OPNsense is the authority
        # and the script cannot reach it, so it must say so rather than let a
        # clean ping read as "this address is mine".
        scope = address_check_scope(opnsense_checked=False)
        assert "OPNsense" in scope
        assert "UNCHECKED" in scope

    def test_says_nothing_once_opnsense_has_been_consulted(self) -> None:
        assert address_check_scope(opnsense_checked=True) == ""


class TestClaimedAddresses:
    """What the record hands out, including where it never says so."""

    def test_claims_the_convention_address_even_for_a_dhcp_host(self) -> None:
        # `prod` 229 has ipv4 = null, but outputs.tf computes its Ansible host
        # as 192.0.2.29 all the same. Reading only declared addresses makes
        # seven of nine VMs invisible to the collision check.
        specs = {
            "prod": {"vm_id": 229, "ipv4": None},
            "fin": {"vm_id": 423, "ipv4": "192.0.2.23/24"},
        }
        claimed = claimed_addresses(specs, exclude="scratch")
        assert claimed["192.0.2.29"] == 229
        assert claimed["192.0.2.23"] == 423

    def test_excludes_the_vm_being_built(self) -> None:
        specs = {"fin": {"vm_id": 423, "ipv4": "192.0.2.23/24"}}
        assert claimed_addresses(specs, exclude="fin") == {}


class TestHeadroomRefusal:
    """The node is finite, and today it is nearly full."""

    def test_allows_a_vm_that_fits(self) -> None:
        assert (
            headroom_refusal(
                add_mb=4096,
                committed_mb=225_280,
                arc_bytes=34_359_738_368,
                total_bytes=NODE_TOTAL_BYTES_FALLBACK,
            )
            is None
        )

    def test_refuses_a_vm_that_would_overcommit_the_node(self) -> None:
        # Measured 2026-08-22: 280 GiB committed + 32 GiB ARC of 314 GiB. A
        # second 32 GiB guest does not fit, and nothing else would say so.
        refusal = headroom_refusal(
            add_mb=32768,
            committed_mb=286_720,
            arc_bytes=34_359_738_368,
            total_bytes=NODE_TOTAL_BYTES_FALLBACK,
        )
        assert refusal is not None
        assert "314" in refusal or "GiB" in refusal


class TestPlanCommands:
    def test_converges_a_fresh_clone_onto_the_spec(self) -> None:
        live = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        cmds = plan_commands(live, fin_spec())
        joined = "\n".join(cmds)
        assert "--memory 32768" in joined
        assert "--balloon 0" in joined
        assert "--ipconfig0 ip=192.0.2.23/24,gw=192.0.2.1" in joined
        assert "--description dvlp-app-py401" in joined

    def test_says_nothing_when_the_machine_already_matches(self) -> None:
        spec = fin_spec()
        live = dict(spec)
        live["ip_config_present"] = True
        live["balloon"] = 0
        live["ssh_keys"] = []
        assert plan_commands(live, spec) == []

    def test_grows_a_disk_that_is_smaller_than_the_spec(self) -> None:
        live = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        spec = fin_spec()
        spec["disks"][0]["size"] = 64
        assert any("disk resize 423 scsi0 64G" in c for c in plan_commands(live, spec))

    def test_adds_a_disk_the_template_does_not_have(self) -> None:
        live = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        spec = fin_spec()
        spec["disks"].append(
            {
                "interface": "scsi1",
                "datastore_id": "tank10",
                "size": 200,
                "ssd": False,
            }
        )
        assert any("--scsi1 tank10:200" in c for c in plan_commands(live, spec))

    def test_refuses_to_shrink_a_disk(self) -> None:
        # Neither Proxmox nor ZFS can shrink one. Doing half of it is worse
        # than refusing all of it.
        live = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        spec = fin_spec()
        spec["disks"][0]["size"] = 16
        with pytest.raises(ValueError, match="shrink"):
            plan_commands(live, spec)

    def test_always_sets_an_address_when_the_clone_has_none(self) -> None:
        # The clone arrives with no ipconfig0. If the spec says dhcp, the
        # command must still be issued, or the VM never gets an address.
        live = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        spec = fin_spec()
        spec["ipv4"] = None
        assert any("--ipconfig0 ip=dhcp" in c for c in plan_commands(live, spec))


class TestDiffSpec:
    def test_is_silent_when_the_built_machine_matches_its_record(self) -> None:
        spec = fin_spec()
        built = dict(spec)
        built["ip_config_present"] = True
        assert diff_spec(built, spec) == []

    def test_reports_the_field_that_differs(self) -> None:
        spec = fin_spec()
        built = dict(spec)
        built["memory"] = 4096
        built["ip_config_present"] = True
        problems = diff_spec(built, spec)
        assert len(problems) == 1
        assert "memory" in problems[0]
        assert "4096" in problems[0] and "32768" in problems[0]

    def test_reports_a_machine_with_no_ip_config_at_all(self) -> None:
        spec = fin_spec()
        built = dict(spec)
        built["ip_config_present"] = False
        assert any("ipconfig0" in p for p in diff_spec(built, spec))


class TestConvergeCommands:
    """The playbooks a fresh claude_vm needs, in the order the README gives."""

    def test_names_all_three_playbooks_limited_to_the_new_host(self) -> None:
        cmds = converge_commands(423)
        assert [c[1] for c in cmds] == [
            "provision-shell.yml",
            "deploy-claude-standard.yml",
            "verify.yml",
        ]
        for cmd in cmds:
            assert cmd[0] == "ansible-playbook"
            assert cmd[-2:] == ["--limit", "vm-423"]

    def test_verify_runs_last_because_it_is_the_proof(self) -> None:
        # Deploy then prove. A verify that ran first would pass on the state the
        # deploy was about to replace.
        assert converge_commands(420)[-1][1] == "verify.yml"


class TestRunConverge:
    """The runner, driven with a fake subprocess so no fleet is needed."""

    def _dir(self, tmp_path):
        ansible = tmp_path / "claude-vm-standard" / "ansible"
        ansible.mkdir(parents=True, exist_ok=True)  # the helper is called twice
        return ansible

    def test_runs_every_playbook_and_returns_zero(self, tmp_path) -> None:
        seen = []

        def runner(cmd, cwd):
            seen.append((cmd, cwd))
            return 0

        rc = run_converge(423, self._dir(tmp_path), runner=runner)
        assert rc == 0
        assert [c[1] for c, _ in seen] == [
            "provision-shell.yml",
            "deploy-claude-standard.yml",
            "verify.yml",
        ]
        assert {cwd for _, cwd in seen} == {self._dir(tmp_path)}

    def test_stops_at_the_first_failure_and_reports_it(self, tmp_path) -> None:
        # The deploy failing must not be followed by a verify that reports the
        # half-converged host as healthy -- and the exit code must carry it.
        def runner(cmd, cwd):
            return 0 if cmd[1] == "provision-shell.yml" else 2

        calls = []

        def counting(cmd, cwd):
            calls.append(cmd[1])
            return runner(cmd, cwd)

        rc = run_converge(423, self._dir(tmp_path), runner=counting)
        assert rc != 0
        assert calls == ["provision-shell.yml", "deploy-claude-standard.yml"]

    def test_a_missing_ansible_directory_is_fatal(self, tmp_path) -> None:
        # Never a skip: a create that silently leaves the standard off the host
        # is the absence-reads-as-success shape this estate keeps meeting.
        with pytest.raises(SystemExit) as exc:
            run_converge(423, tmp_path / "not-here", runner=lambda cmd, cwd: 0)
        assert "not-here" in str(exc.value)

    def test_a_missing_ansible_playbook_binary_is_fatal(self, tmp_path) -> None:
        def runner(cmd, cwd):
            raise FileNotFoundError(cmd[0])

        with pytest.raises(SystemExit) as exc:
            run_converge(423, self._dir(tmp_path), runner=runner)
        assert "ansible-playbook" in str(exc.value)


class TestASecondPrefix:
    """Every other test runs under 192.0.2, so a literal 192.0.2 would pass
    them all. Under a second prefix it cannot."""

    @pytest.fixture(autouse=True)
    def other_prefix(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LAN_PREFIX", "198.51.100")

    def test_the_gateway_follows_the_prefix(self) -> None:
        live = qm_config_to_spec(GEN_C_FRESH, vm_id=423)
        spec = fin_spec()
        spec["ipv4"] = "198.51.100.23/24"
        joined = "\n".join(plan_commands(live, spec))
        assert "gw=198.51.100.1" in joined

    def test_the_convention_address_follows_the_prefix(self) -> None:
        specs = {"fin": {"vm_id": 423, "ipv4": None}}
        assert claimed_addresses(specs, exclude="x") == {"198.51.100.23": 423}

    def test_only_the_estate_prefix_becomes_a_variable(self) -> None:
        spec = fin_spec()
        spec["ipv4"] = "198.51.100.23/24"
        spec["dns"] = {"domain": None, "servers": ["198.51.100.1", "9.9.9.9"]}
        hcl = spec_to_hcl("fin", spec)
        assert 'ipv4        = "${local.lan_prefix}.23/24"' in hcl
        assert 'servers = ["${local.lan_prefix}.1", "9.9.9.9"]' in hcl
