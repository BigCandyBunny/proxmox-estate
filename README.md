# proxmox-estate

OpenTofu description of the VM estate on `pve.justresults.no` (192.0.2.11), a single PVE 9.1.7
node. Written 2026-08-01 against the estate as it actually is, not as it was assumed to be.

**Status: eight VMs adopted and tagged.** `tofu plan` reports `No changes. Your infrastructure
matches the configuration.` Two VMs remain inventory-only; see below.

## Why this exists

Not to create VMs — they all exist already. Two reasons:

1. **The inventory.** `tofu output -json ansible_inventory` replaces the hand-maintained
   `inventory.ini` in `claude-vm-standard`, a file that silently lies the moment reality diverges.
2. **The record.** The estate has two generations built a year apart, and describing both in one map
   makes the drift visible instead of anecdotal.

At eleven VMs, Tofu's honest value is documentation and repeatability, not speed. It pays back the
first time a box is rebuilt from scratch.

## Setup

```
export PROXMOX_VE_API_TOKEN="$(cat ~/.config/pve-token)"
tofu init
tofu plan          # must report 0 to change, 0 to destroy
```

The token is `root@pam!claude-api-user`. Its secret never enters this repo.

## The rule

**A clean plan is not a safe plan.** Adopting `ai`/425 reported `1 to change` with a single `cdrom`
diff, and the apply **rebooted the VM** — 1m51s, uptime back to zero, an unannounced outage on the
host running Hermes. Nothing in the plan said so. `0 to destroy` means nothing will be deleted; it
says nothing about downtime.

Every resource now sets `reboot_after_update = false` (the provider defaults it to **true**). A
change that needs a power cycle fails loudly instead of taking one, and the restart becomes a
deliberate `qm shutdown` / `qm start` in a window you chose.

**Never reconcile by applying.** A plan that proposes changes means *this file does not yet describe
the machine*, not that the machine has drifted. Fix the HCL until the plan is empty. Applying a
mismatch rewrites live production VMs to match a guess.

Every resource carries `prevent_destroy = true`. Destroying a VM requires deleting that line first —
a code change with a diff and a reviewer, not a plan side effect.

## What is managed, and what is not

`local.managed` is computed, not hand-listed, so it cannot go stale:

```hcl
managed = { for k, v in local.vms : k => v
            if alltrue([for d in v.disks : floor(d.size) == d.size]) }
```

**Managed (9)** — `vbtpro` 222, `jesse` 224, `nfs` 226, `prod` 229, `n8n` 230, `web` 420,
`aiec` 421, `ai` 425, `dvlp` 428.

**Inventory-only (1)** — `fin` 423 (104.5 GiB).

The bpg provider types `disk.size` as *"The disk size in gigabytes"* and rejects a fraction outright
(`Attribute must be a whole number, got 38.5`, confirmed by plan on 2026-08-01). Five Gen A VMs had
fractional disks. Three were stopped, so their disks were grown to the next whole GiB — 222
38.5→39, 224 17.5→18, 226 13.5→14, half a gigabyte each on `fast10` — and they adopted cleanly.

**Growing a disk is irreversible**: neither Proxmox nor ZFS can shrink one. That is why it was done
only on powered-off VMs. `fin` 423 and `ai` 425 are running production and stay inventory-only until
they are stopped or rebuilt from template 8003. They still appear in the Ansible inventory, which
reads `local.vms` rather than the resources, so `ai` 425 is not lost from `claude_vms`.

**Out of scope entirely** — `327 win` (Windows Server 2025 on OVMF with a TPM; modelling
`efi_disk`/`tpm_state` to import it risks rebuilding a machine Tofu buys nothing for), and templates
`8001`/`8002`/`8003`. The golden template 8003 was built by hand on purpose: a template is built once
and cloned forever, so describing it in Tofu would be ceremony around a one-off. **Clones** are what
Tofu should own.

## Conventions this file preserves

- The VMID's last two digits are the IP's last octet — 420 → `.20`, 229 → `.29`.
- The description prefix is the class: `prod-`, `dvlp-`, `temp-`.
- `n8n`'s description genuinely begins with `#`. It is matched, not tidied.
- `web` 420 and `aiec` 421 still carry `temp-nfs-ubuntu206`, inherited from template 8001 and never
  renamed. That staleness is the fingerprint of the drift and is recorded rather than corrected.

## Deliberate non-changes

Adoption must change nothing, so the config mirrors reality even where reality is untidy:

- **`on_boot = false`** — no managed VM sets it; only 327 does. Declaring `true` would silently
  change boot behaviour on five machines.
- **`tags`** — `tofu` marks Tofu ownership, `claude_vms` marks which hosts get the Claude standard.
  Generation is deliberately *not* tagged: it is already in `local.vms`, and a `gen-b` tag becomes a
  lie the moment the host is rebuilt from 8003.
- **No `agent` block** — the guest agent is absent everywhere. Declaring one writes config where
  there is none, and enabling it before a host is rebuilt from 8003 would make the provider block
  waiting for an IP that never arrives.
- **`scsi_hardware` and `numa` differ by generation** — recorded, not normalised. Normalising would
  rewrite live disk controllers.

## Known wart

The provider warns that `network_device.enabled` is deprecated and suggests removing the block. It
cannot be removed: `network_device` is a list of *objects*, and every field of the object is
required. The warning is unavoidable until the provider changes its schema.

## Next

1. **Wire the inventory into `claude-vm-standard`** and delete `ansible/inventory.ini`. All four
   `claude_vms` are now discoverable by tag — but note `ai` 425 is tagged **by hand**, since Tofu
   does not manage it. That hand tag is load-bearing until 425 is adopted.
2. **Adopt `fin` 423** next time it is stopped for maintenance: grow its disk 104.5 → 105 GiB and it
   joins `managed` by itself. It is the last Gen A machine outside Tofu.
3. **Back up the state file.** It is local and gitignored. From here `tofu apply` can modify real
   VMs, and `prevent_destroy` is the only thing between a bad edit and a deleted machine.
