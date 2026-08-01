# proxmox-estate

OpenTofu description of the VM estate on `pve.justresults.no` (192.0.2.11), a single PVE 9.1.7
node. Written 2026-08-01 against the estate as it actually is, not as it was assumed to be.

**Status: adopted, never applied.** `tofu plan` reports `5 to import, 0 to add, 0 to change,
0 to destroy`. No `tofu apply` has been run and no state file exists.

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

**Managed (5)** — `prod` 229, `n8n` 230, `web` 420, `aiec` 421, `dvlp` 428. All Gen B, all
whole-gigabyte disks.

**Inventory-only (5)** — `vbtpro` 222, `jesse` 224, `nfs` 226, `fin` 423, `ai` 425. All Gen A, and
every one has a disk that is **not a whole number of gibibytes**: 39424M, 17920M, 13824M, 107008M,
91648M — 38.5, 17.5, 13.5, 104.5 and 89.5 GiB.

The bpg provider types `disk.size` as *"The disk size in gigabytes"* and rejects `38.5` outright
(`Attribute must be a whole number, got 38.5`, confirmed by plan on 2026-08-01). Rounding up would
**grow a live production disk** on the next apply; rounding down is impossible. So these five are
described here and never managed. They still appear in the Ansible inventory, which reads
`local.vms` rather than the resources — `ai` 425 is a `claude_vm` and is not lost.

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
- **`tags = []`** — no VM on the node carries a tag. Tagging is the *next* commit, and the point at
  which the inventory can read tags instead of `local.vms`.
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

1. **Tag the managed VMs** (`claude_vms`, `gen-a`/`gen-b`) as a standalone commit, then switch the
   inventory output to read tags.
2. **Wire the inventory into `claude-vm-standard`** and delete `ansible/inventory.ini`.
3. **Rebuild a Gen A host from template 8003.** Its disk becomes a whole number of GiB, and it moves
   from inventory-only to managed on its own — no code change needed, because `local.managed` is
   computed. `aiec` 421 is the natural first candidate.
