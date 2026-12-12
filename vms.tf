# The VM estate, as it actually is on pve.justresults.no (verified 2026-08-01).
#
# NOTHING HERE HAS BEEN APPLIED. These resources describe eleven VMs that already
# exist and were built by hand; `imports.tf` adopts them into state. Read the
# README before running anything — a blind `tofu apply` against this file is the
# one way to turn a documentation exercise into an outage.
#
# Convention preserved from the hand-built estate: the VMID's last two digits are
# the IP's last octet (420 -> .20, 229 -> .29), and the description prefix is the
# class (prod-, dvlp-, temp-).

locals {
  # Three generations, and the difference is the whole reason this file exists.
  # Gen A (Nov 2024, qemu 9.0.2) has cloud-init and cpu "host"; Gen B (Nov 2025,
  # qemu 10.0.2) has neither cloud-init nor sshkeys; Gen C is a clone of golden
  # template 8003, which restores cloud-init on the Gen B hardware shape. B is
  # the odd one out, not A — every default below is keyed accordingly. Modelling
  # them in one map is what makes the drift visible instead of anecdotal.
  vms = {
    vbtpro = {
      vm_id       = 222
      description = "prod-app-vbt201"
      # 10 cores on 1 socket, not the estate's 2/2 — grown by hand for the
      # trade-flow quant workload. Recorded 2026-08-17 after a plan proposed
      # cutting it back to 2; the machine is right and this file was stale.
      cores       = 10
      sockets     = 1
      memory      = 32768
      cpu_type    = "host"
      generation  = "A"
      mac_address = "BC:24:11:F9:9E:37"
      ipv4        = null # dhcp
      claude_vm   = true
      # NIC firewall, set live 2026-12-12: PVE filters VM-to-VM traffic, and only on
      # a card that carries this flag. Without it here an apply takes it off again.
      firewall = true
      disks = [
        { interface = "scsi0", datastore_id = "fast10", size = 120, ssd = true }, # grown by hand, recorded 2026-12-08
        { interface = "scsi1", datastore_id = "tank10", size = 500, ssd = true },
      ]
    }

    jesse = {
      vm_id       = 224
      description = "prod-app-jesse202"
      cores       = 4
      memory      = 8192
      cpu_type    = "host"
      generation  = "A"
      mac_address = "BC:24:11:31:1E:65"
      ipv4        = null
      claude_vm   = true
      firewall    = true # as vbtpro
      # Note sata0, not scsi1 — the only VM in the estate with a SATA disk.
      disks = [
        { interface = "scsi0", datastore_id = "fast10", size = 48, ssd = true }, # grown by hand, recorded 2026-12-08
        { interface = "sata0", datastore_id = "tank10", size = 200, ssd = false },
      ]
    }

    # `nfs` 226 decommissioned 2026-08-17. It served /nfs/ib-data, which no host
    # mounted any more, and held ib_trading_data — 4.9M 5-min bars, 2022-07-13 to
    # 2025-11-26, collection dead since 2025-11-27. Dumped to
    # /mnt/data/archive/ib_trading_data_20260817.dump on .22 and restored there as
    # `ib_trading_data_archive` before the destroy. See
    # docs/plans/decommission-vm-226-plan.md.

    prod = {
      vm_id       = 229
      description = "prod-app-py203"
      cores       = 2
      memory      = 32768
      cpu_type    = "x86-64-v2-AES"
      generation  = "B"
      mac_address = "BC:24:11:5D:0E:CB"
      ipv4        = null
      # Was false, on a reason that no longer exists: it pointed at
      # ansible/inventory.ini, the hand-maintained file claude-vm-standard deleted
      # when inventory became tag-derived. Brought into the standard 2026-08-05.
      claude_vm = true
      disks = [
        # Moved off the unmirrored NVMe (local-lvm) onto fast10 on 2026-12-07.
        { interface = "scsi0", datastore_id = "fast10", size = 64, ssd = false },
      ]
    }

    n8n = {
      vm_id       = 230
      description = "#prod-app-n8n204" # the leading # is real; do not "fix" it
      cores       = 4
      memory      = 32768
      cpu_type    = "x86-64-v2-AES"
      generation  = "B"
      mac_address = "BC:24:11:81:94:47"
      ipv4        = null
      claude_vm   = false # retired 2026-12-07, stopped until destroyed
      disks = [
        { interface = "scsi0", datastore_id = "local-lvm", size = 50, ssd = false },
      ]
    }

    web = {
      vm_id       = 420
      description = "temp-nfs-ubuntu206" # stale: cloned from 8001, never renamed
      cores       = 2
      memory      = 32768
      cpu_type    = "x86-64-v2-AES"
      generation  = "B"
      mac_address = "BC:24:11:A3:6C:FD"
      ipv4        = null
      claude_vm   = false # retired 2026-12-07, stopped until destroyed
      disks = [
        { interface = "scsi0", datastore_id = "local-lvm", size = 32, ssd = false },
      ]
    }

    aiec = {
      vm_id       = 421
      description = "temp-nfs-ubuntu206" # stale, same as 420
      cores       = 2
      memory      = 32768
      cpu_type    = "x86-64-v2-AES"
      generation  = "B"
      mac_address = "BC:24:11:B8:04:FE"
      ipv4        = null
      claude_vm   = false # retired 2026-12-07, stopped until destroyed
      disks = [
        { interface = "scsi0", datastore_id = "local-lvm", size = 32, ssd = false },
      ]
    }

    # Rebuilt from template 8003 on 2026-08-22. The Gen A machine that held this
    # VMID is gone — 16 GiB RAM, 104.5 GiB on fast10 and a 500 GiB tank10 disk,
    # none of which exist on the node any more. With it went the fractional disk
    # that kept 423 inventory-only: 32 GiB is whole, so the computed `managed`
    # filter adopts it with no code change, exactly as the README predicted.
    fin = {
      vm_id       = 423
      description = "dvlp-app-py401"
      cores       = 2
      memory      = 32768 # sized 2026-08-22, up from template 8003's 4096 default
      cpu_type    = "x86-64-v2-AES"
      # Generation C is the 8003 era, and it is not B. B (Nov 2025) is defined by
      # having no cloud-init at all; this machine has one. `generation` records
      # when a machine was BUILT — 2026-08-22 here — which is why `ai` keeps "A"
      # after converging on the 8003 shape and this one cannot borrow "B".
      generation  = "C"
      mac_address = "BC:24:11:A0:A0:4B"
      ipv4        = "${local.lan_prefix}.23/24"
      # In the Claude standard from the 2026-08-22 repurpose until retirement.
      claude_vm = false # retired 2026-12-07, stopped until destroyed
      agent     = true
      # 8003 seeds the builder's root@pve key beside leif's, so every clone of it
      # carries two. Recorded rather than stripped: dropping it here would be
      # undone by the next rebuild, and the config would stop matching the guest.
      ssh_keys = [var.pve_root_public_key, var.ssh_public_key]
      # A nameserver but no search domain — 8003 sets none.
      dns = { domain = null, servers = ["${local.lan_prefix}.1"] }
      disks = [
        { interface = "scsi0", datastore_id = "local-lvm", size = 32, ssd = false },
      ]
    }

    ai = {
      # Renumbered 425 -> 225 on 2026-08-01 by backup + restore, because the
      # estate's VMID convention encodes class in the leading digit: 2xx is prod,
      # 4xx is dvlp. Hermes is production, so a 4xx id was a standing lie. 225
      # was free and 225 % 100 == 25, so the .25 address is unchanged.
      #
      # Tofu could not do this: vm_id is force-new, so changing it plans a
      # destroy/create — caught by prevent_destroy. The renumber happened on the
      # hypervisor and was re-imported here.
      vm_id = 225
      # Was `dvlp-app-ibkr400` plus a corrupted `scsi1: tank10:vm-101-disk-0`
      # fragment pointing at a VM that no longer exists. Replaced rather than
      # matched verbatim: the machine changed class, so the description had to.
      # 207 continues the prod build sequence (vbt201 ... ubuntu206).
      description = "prod-ai-hermes207"
      cores       = 2
      memory      = 32768
      cpu_type    = "host"
      generation  = "A"
      mac_address = "BC:24:11:31:27:54"
      ipv4        = "${local.lan_prefix}.25/24"
      claude_vm   = true
      disks = [
        { interface = "scsi0", datastore_id = "fast10", size = 90, ssd = true },
      ]

      # Converged to the template 8003 shape on 2026-08-01: disk grown 89.5 -> 90
      # GiB, then virtio-scsi-single + iothread + numa off + guest agent +
      # NIC firewall. `generation` above stays "A" because it records when the
      # machine was BUILT, which no later change can alter; these fields record
      # what it is NOW. The two must not be conflated.
      #
      # cpu_type stays "host" deliberately. 8003 uses x86-64-v2-AES, a baseline
      # chosen for live-migration portability — worthless on a single node, and
      # it would cost this host AVX2/AVX-512, which is exactly what an inference
      # box should not give up.
      scsi_hw  = "virtio-scsi-single"
      iothread = true
      numa     = false
      firewall = true
      agent    = true
      cdrom    = true # sata0: cdrom, an empty drive; declaring it stops the
      # provider proposing its removal
      dns = { domain = "ai.home.justresults.no", servers = ["${local.lan_prefix}.1"] }
    }

    dvlp = {
      vm_id       = 428
      description = "dvlp-app-py403"
      # 4 cores, cpu host and a 160 GiB root since the 2026-12-07 consolidation
      # made it the one development host; recorded 2026-12-08.
      cores       = 4
      memory      = 32768
      cpu_type    = "host"
      generation  = "B"
      mac_address = "BC:24:11:5A:5F:AA"
      ipv4        = null
      claude_vm   = true
      disks = [
        { interface = "scsi0", datastore_id = "local-lvm", size = 160, ssd = false },
        { interface = "scsi1", datastore_id = "fast10", size = 60, ssd = true },
        { interface = "scsi2", datastore_id = "tank10", size = 200, ssd = false },
      ]
      # Not declared: scsi3, 300 GiB on tank10, backup=0. The lake copy at /mnt/lake,
      # imported on demand from vm-222 (claude-vm-standard
      # docs/plans/vm-consolidation-plan.md). The provider tracks only the disks it
      # was given, so declaring it makes the plan ADD a disk on scsi3 (measured
      # 2026-12-08), and the disk block has no `backup` field either.
    }
  }

  # Which VMs Tofu can actually own, decided by the data rather than by a list
  # someone has to remember to update.
  #
  # The bpg provider expresses disk size as WHOLE GIGABYTES ("The disk size in
  # gigabytes", type number) and rejects a fraction outright — "Attribute must be
  # a whole number, got 38.5", confirmed by plan on 2026-08-01. Five Gen A VMs had
  # disks that were not a whole number of GiB.
  #
  # Three of them were stopped, so their disks were grown to the next whole GiB
  # (222 38.5->39, 224 17.5->18, 226 13.5->14; +0.5G each on fast10) and they
  # adopted cleanly. Growing a disk is IRREVERSIBLE — neither Proxmox nor ZFS can
  # shrink — which is why it was done only where the VM was powered off.
  #
  # `ai` was the fourth: grown 89.5 -> 90 GiB online, then converged on the 8003
  # shape and renumbered 425 -> 225. One remains: fin/423 at 104.5 GiB, running
  # production, inventory-only until it is stopped or rebuilt from template 8003.
  # No code change is needed when that happens — this filter is computed, so a
  # whole-GiB disk moves the VM into `managed` on its own.
  managed = {
    for k, v in local.vms : k => v
    if alltrue([for d in v.disks : floor(d.size) == d.size])
  }

  # Present in the inventory and the docs, deliberately outside Tofu's ownership.
  inventory_only = {
    for k, v in local.vms : k => v
    if !alltrue([for d in v.disks : floor(d.size) == d.size])
  }

  # Deliberately unmanaged, and each for a reason:
  #   327 win   — Windows Server 2025 on OVMF with a TPM and two mounted ISOs.
  #               Modelling efi_disk/tpm_state to import it risks a rebuild of a
  #               machine Tofu buys nothing for. Stays hand-managed.
  #   8001/8002 — legacy templates. 8001 is the drift source (no cloud-init) and
  #               is kept only as a fallback.
  #   8003      — the golden template. Built by hand on purpose: a template is
  #               built once and cloned forever, so describing it in Tofu would
  #               be ceremony around a one-off. Clones are what Tofu should own.
  unmanaged_vmids = [327, 8001, 8002, 8003]
}

resource "proxmox_virtual_environment_vm" "estate" {
  for_each = local.managed

  node_name   = var.node_name
  vm_id       = each.value.vm_id
  name        = each.key
  description = each.value.description
  # Two tags, each with a job:
  #   claude_vms — "which machines get the Claude standard" becomes a fact about
  #                the estate rather than a line in a file someone must remember
  #                to update. This is what the Ansible inventory reads.
  #   tofu       — marks ownership. In the PVE UI a tagged VM is one where a
  #                hand edit will be reverted by the next apply; an untagged one
  #                is hand-managed. Without this the boundary is invisible.
  #
  # Deliberately NOT tagging generation. It is already recorded in local.vms, and
  # a gen-b tag becomes a lie the moment the host is rebuilt from template 8003 —
  # which is exactly the stale-metadata problem tagging is meant to solve.
  #
  # Proxmox sorts tags alphabetically and lowercases them; sort() here so the
  # config matches what the API returns and the plan does not churn.
  tags = sort(concat(["tofu"], each.value.claude_vm ? ["claude_vms"] : []))

  # Adopting running machines. Tofu must not decide their power state.
  # on_boot is false across the managed set — only 327 (Windows, unmanaged) sets
  # it. Declaring true here would silently change boot behaviour on first apply.
  started = true
  on_boot = false

  # Learned the hard way on 2026-08-01: adopting `ai` reported "1 to change"
  # with only a cdrom diff, and the apply REBOOTED the VM — 1m51s, uptime back
  # to zero, an unannounced outage on the host running Hermes. Nothing in the
  # plan said so; "0 to destroy" is not the same as "no downtime".
  #
  # false means the provider may not power-cycle a VM to land an update. A change
  # that needs a restart now fails loudly instead, and the restart becomes a
  # deliberate `qm shutdown`/`qm start` in a window you chose.
  reboot_after_update = false

  cpu {
    cores   = each.value.cores
    sockets = try(each.value.sockets, 2) # 2 estate-wide; vbtpro runs 1
    type    = each.value.cpu_type
    numa    = try(each.value.numa, each.value.generation == "A")
  }

  # `floating` maps to PVE's `balloon`. 0 disables ballooning, the estate default
  # from 2026-08-17: guest memory is pinned so the committed figure is a fact
  # rather than something that floats under load.
  #
  # ⚠ THIS IS A RECORD, NOT ENFORCEMENT. Adding it produced `No changes` against
  # six live VMs that had ballooning ON — provider 0.66 does not reconcile balloon
  # for an existing VM, so `tofu plan` will never report balloon drift and never
  # correct it. The live setting was made with `qm set --balloon 0`. Whether this
  # takes effect on a rebuild is UNVERIFIED; it has only been observed NOT to
  # apply to existing machines.
  #
  # Nothing was lost by turning it off. ARC is hard-capped by `zfs_arc_max`, so
  # memory a balloon reclaims cannot reach ZFS anyway: ARC will not grow into it.
  # The estate was paying ballooning's non-determinism for no ZFS benefit.
  #
  # The cap is 32 GiB, not the 16 recorded here until 2026-08-22 — measured as
  # `c_max = 34359738368` in /proc/spl/kstat/zfs/arcstats, which is also what
  # /sys/module/zfs/parameters/zfs_arc_max reads. The old figure understated the
  # estate's real commitment by 16 GiB and was never measured.
  #
  # After sizing `fin` to 32 GiB: 280 GiB committed + 32 GiB ARC = 312 of 314.
  # That is the whole node on paper. It holds because committed is not used —
  # 55 GiB was actually in use at the time — but there is no room for another
  # 32 GiB guest, so the next one needs a decision, not a default. A VM that
  # genuinely wants to float sets `balloon_mb` to its floor, and says here why.
  memory {
    dedicated = each.value.memory
    floating  = try(each.value.balloon_mb, 0)
  }

  operating_system {
    type = "l26"
  }

  # Gen A uses virtio-scsi-pci without iothread; B and C use virtio-scsi-single
  # with it. Recorded, not normalised — normalising here would rewrite live disk
  # controllers on the next apply. A VM converged to the 8003 shape overrides the
  # generation default explicitly (see `ai`).
  scsi_hardware = try(each.value.scsi_hw, each.value.generation == "A" ? "virtio-scsi-pci" : "virtio-scsi-single")

  dynamic "disk" {
    for_each = each.value.disks
    content {
      interface    = disk.value.interface
      datastore_id = disk.value.datastore_id
      size         = disk.value.size
      ssd          = disk.value.ssd
      iothread     = try(each.value.iothread, each.value.generation != "A")
    }
  }

  # network_device is a plain list-of-objects attribute in bpg 0.111, not a nested
  # block, so every field must be present even when null. Block syntax fails here.
  network_device = [{
    bridge      = "vmbr0"
    model       = "virtio"
    mac_address = each.value.mac_address
    # Gen A does not set firewall=1 on the NIC; B and C do.
    firewall = try(each.value.firewall, each.value.generation != "A")
    # The provider deprecates `enabled` and suggests removing the block instead,
    # but this is a required field of a required object — it cannot be omitted.
    # The warning is unavoidable until the provider changes the schema.
    enabled      = true
    disconnected = false
    mtu          = null
    queues       = null
    rate_limit   = null
    trunks       = null
    vlan_id      = null # the bridge is not VLAN-aware
  }]

  # The guest agent is absent on every VM that has not been converged to the
  # 8003 shape, so no block is emitted for them: declaring one writes config
  # where there is none, and enabling it would make the provider block waiting
  # for an IP that never arrives. `ai` and `fin` have it installed and answering.
  dynamic "agent" {
    for_each = try(each.value.agent, false) ? [1] : []
    content {
      enabled = true
    }
  }

  # An empty CD drive on sata0. Only `ai` has one; not declaring it makes the
  # provider propose removing it.
  dynamic "cdrom" {
    for_each = try(each.value.cdrom, false) ? [1] : []
    content {
      interface = "sata0"
      # Defaults to false, which would disable a drive that is really there.
      enabled = true
    }
  }

  # Gen A and Gen C have a cloud-init drive; Gen B has none at all, which is the
  # defect — a Gen B machine cannot be reconfigured without touching it by hand.
  dynamic "initialization" {
    for_each = each.value.generation != "B" ? [1] : []
    content {
      datastore_id = each.value.disks[0].datastore_id
      user_account {
        username = "leif"
        keys     = try(each.value.ssh_keys, [var.ssh_public_key])
      }
      # Only `ai` and `fin` set a search domain and nameserver. Omitting the
      # block where one exists proposes deleting the guest's DNS config.
      dynamic "dns" {
        for_each = try([each.value.dns], [])
        content {
          domain  = dns.value.domain
          servers = dns.value.servers
        }
      }

      # Always present on Gen A, even for the DHCP hosts: reality carries
      # `ipconfig0: ip=dhcp`, so omitting this block makes the provider propose
      # REMOVING the cloud-init network config from a live VM.
      ip_config {
        ipv4 {
          address = each.value.ipv4 == null ? "dhcp" : each.value.ipv4
          gateway = each.value.ipv4 == null ? null : local.gateway
        }
      }
    }
  }

  # Gen A and Gen C boot with a serial console (`serial0: socket`, `vga: serial0`),
  # which is how these machines are reachable when networking misbehaves. Not
  # declaring it makes the provider propose removing it — losing the out-of-band
  # console on exactly the machines most likely to need one.
  dynamic "serial_device" {
    for_each = each.value.generation != "B" ? [1] : []
    content {
      device = "socket"
    }
  }

  lifecycle {
    # These are live machines, several of them production. Destroy must be a
    # deliberate act with a code change behind it, never a plan side effect.
    #
    # Lifted once, 2026-08-17, to destroy `nfs` 226 and restored in the same
    # session — it is resource-wide, not per-instance, so retiring one VM has no
    # other route. Any future retirement repeats that: lift, apply, restore, and
    # re-plan to 0/0/0 before committing.
    prevent_destroy = true

    ignore_changes = [
      # cloud-init regenerates these; they are not drift.
      initialization[0].user_account[0].password,
      # Set at build time and meaningless to reconcile against a hand-built VM.
      started,
      # The provider cannot round-trip an EMPTY cdrom drive: it reads back
      # `enabled = false` for `sata0: cdrom,media=cdrom` however it is written,
      # so the config and the read never agree and the diff is perpetual. Left
      # unignored it would re-apply — and therefore re-reboot — on every run.
      cdrom,
    ]
  }
}
