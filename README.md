# proxmox-estate

OpenTofu description of the VM estate on `pve.justresults.no` (octet .11), a single PVE 9.1.7
node. Written 2026-08-01 against the estate as it actually is, not as it was assumed to be.

**Status: nine VMs adopted, nothing inventory-only; five tagged `claude_vms`, four retired.**
`tofu plan` reports `No changes. Your infrastructure matches the configuration.`

## Why this exists

Originally not to create VMs — they all existed already — and that is still true of **Tofu**, which
adopts rather than builds. Since 2026-08-22 the repo does build them, but from the record and not in
HCL: `scripts/new_vm.py` clones template 8003 into the shape a `local.vms` entry declares. Putting
that in the resource was tried and rejected on evidence — a `clone` block on the shared resource
plans a destroy/replace of all nine adopted VMs, and `prevent_destroy` errors the plan out.

Three reasons, then:

1. **The inventory.** `tofu output -json ansible_inventory` is a machine-readable estate map, which
   replaced the hand-maintained `inventory.ini` in `claude-vm-standard` — a file that silently lied
   the moment reality diverged. That repo has since gone further and derives its inventory straight
   from Proxmox tags (`ansible/inventory/proxmox_tag.py`), so membership is asked for rather than
   recorded in either place. The Tofu output remains the map; the tags decide who gets what.
2. **The record.** The estate has three generations — Nov 2024, Nov 2025 and clones of template
   8003 — and describing them in one map makes the drift visible instead of anecdotal.
3. **The source for a build.** `new_vm.py` reads `local.vms`, so declaring a VM and building it are
   the same act, in that order. Before this, a machine was built by hand and its shape transcribed
   into the record afterwards — which is a chase, and it lost every race it ran.

At ten VMs, Tofu's honest value is documentation and repeatability, not speed. It pays back the
first time a box is rebuilt from scratch.

## State backup

`terraform.tfstate` is the only record of which nine VMs Tofu owns. Lose it and you re-import them
all by hand — and until you do, `tofu apply` reads every VM as absent and tries to **create** them
against VMIDs that already exist. `prevent_destroy` does not help there: it guards deletion, not
creation.

It stays gitignored — it holds cipassword hashes and ssh keys in clear, so the repo is not the
backup. Instead it is copied to the same TrueNAS box that holds the vzdump archives, reached through
the PVE node which mounts the NFS export:

```
./scripts/apply.sh            # backs up, applies, backs up again
./scripts/backup_state.py     # after a manual apply
./scripts/backup_state.py --list
```

Snapshots land in `/mnt/pve/proxmox_backup/tofu-state/`, mode 600, **beside** `dump/` rather than
inside it so `pvesm` never lists them as guest backups. Names are content-addressed —
`tfstate-<utc>-s<serial>-<sha8>.json.gz` — so a run that changes nothing uploads nothing, and
reverting to an earlier state is recognised rather than stored twice. Thirty are kept.

`apply.sh` backs up **before** as well as after: the "before" copy is what you restore if an apply
leaves state wrong, and it is free when unchanged. If the apply succeeds but the backup fails, it
says so loudly and exits 3 — the apply is not re-run to "fix" it.

**Honest limitation:** OpenTofu has no post-apply hook, so this is a wrapper, and a bare
`tofu apply` bypasses it. Alias it, or run `backup_state.py` yourself afterwards.

To restore:

```
ssh root@"$(cat ~/.config/lan-prefix).11" 'zcat /mnt/pve/proxmox_backup/tofu-state/<snapshot>' > terraform.tfstate
tofu plan     # must report no changes
```

## The gate

```
make check      # ruff, pyright, pytest, tofu fmt -check, tofu validate
make fix        # apply the formatting the gate only checks for
```

CI runs that command and the `guard.py ci` pre-push hook runs it, so what fails on a runner is what
fails on the laptop. `tofu plan` is not in it: a runner has no PVE token and no route to the node,
and a plan that cannot reach the node is red for a reason that says nothing about the change.

## Building a new VM

The record comes first. Declare the VM in `local.vms`, then build what it describes:

```
./scripts/new_vm.py create <name> --dry-run   # every qm command, run nothing
./scripts/new_vm.py create <name>             # clone 8003, converge, start, prove
./scripts/apply.sh                            # import + write the tags
```

`create` ends by re-reading the machine and diffing it against the record, and exits 3 if they
disagree. That is the point: the old flow built first and transcribed afterwards, so a mismatch
surfaced later as a plan diff nobody expected.

**A `claude_vm` is then converged, not just told to be.** Once the machine matches its record,
`create` runs `provision-shell.yml`, `deploy-claude-standard.yml` and `verify.yml` against it,
`--limit`ed to the new host, and stops at the first failure — a verify after a failed deploy would
report on a host nobody finished building. Until 2026-08-24 those three lines were *printed* as a
suggestion, which is how `fin` (423) was built on 2026-08-22 carrying the `claude_vms` tag and none
of the standard: no hooks, no Tier 0, nothing the tag promises. Template 8003 bakes the
prerequisites (`ruff`, `pyright`, `uv`) and deliberately holds no `~/.claude` at all, so a fresh
clone has the standard only if something puts it there. `--no-converge` restores the old behaviour
and prints the commands instead.

`./scripts/apply.sh` stays a printed next step, deliberately: it writes Tofu state, and state is
this repo's whole risk.

`./scripts/new_vm.py describe <vmid>` goes the other way — it prints the `local.vms` entry for a
machine that already exists, which is how a hand-built VM gets adopted without transcription.

It refuses to build on: a VMID already in use (`--rebuild` overrides, and takes a vzdump first), a
fractional disk, a disk that would shrink, a description with no class prefix, a generation that
does not match the template, an address another entry already claims, an address that answers on
the LAN, or a VM the node has no memory for (`--allow-overcommit` overrides).

### Choosing a VMID, which is choosing an address

Three authorities decide whether a VMID is free, and only two of them are reachable from the control
node:

| Authority | Answers | Reachable |
| --- | --- | --- |
| `qm list` on the node | which VMIDs exist | yes |
| `local.vms` | which addresses the record hands out, via `vmid % 100` | yes |
| **OPNsense** (.1) | the DHCP pool, static mappings, reservations | **no** — no read-only API credential |

Occupied suffixes as of 2026-08-22:

```
222->.22  224->.24  225->.25  229->.29  230->.30  327->.27
420->.20  421->.21  423->.23  428->.28  8003->.03
```

A free VMID is **not** a free address. `429` was unused and `.29` is `prod` 229's — building it put
a second machine on a production host's address for two minutes, visible in the control node's ARP
table, which is what both address guards were written from. In the 4xx block only **426** has a free
suffix, `.26` having been released by the 226 decommission.

Silence is not evidence either: `.26` and `.12` do not answer, and neither fact says whether they sit
inside the DHCP pool. Only OPNsense knows, and until it has a read-only API key here, `new_vm.py`
prints that the pool went unchecked rather than letting a clean ping read as proof.

**Prefer `ipv4 = null`.** Seven of nine entries are DHCP already, and a static address written into
cloud-init is a claim staked without asking the router. But DHCP moves the risk rather than removing
it: `outputs.tf` computes `ansible_host` as `<prefix>.<vmid % 100>` whatever the record says, so a
guest that leases anything else is reachable *and* wrong — Ansible keeps addressing a host nobody
answers on. The address therefore has to be reserved in OPNsense against the VM's MAC, and `create`
reads the guest agent after boot to prove the machine actually landed on its convention address.
That check is the reason DHCP is safe here rather than merely easier.

## Setup

```
printf '<first three octets>\n' > ~/.config/lan-prefix   # once per machine, mode 600, never committed
export PROXMOX_VE_API_TOKEN="$(cat ~/.config/pve-token)"
tofu init
tofu plan          # must report 0 to change, 0 to destroy
```

The token is `root@pam!claude-api-user`. Its secret never enters this repo.

The LAN prefix stays out of the repo too. `variables.tf` (`local.lan_prefix`) and `scripts/lan.py`
read `~/.config/lan-prefix`; `TF_VAR_lan_prefix` and `LAN_PREFIX` override it. With none of them set,
plan and the scripts stop rather than guess. The last octet stays in the code: it is the VMID convention.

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

**Managed (9)** — `vbtpro` 222, `jesse` 224, `ai` 225, `prod` 229, `n8n` 230, `web` 420,
`aiec` 421, `fin` 423, `dvlp` 428. `n8n`, `web`, `aiec` and `fin` were retired on 2026-12-07 and
are stopped until destroyed on or after 2026-12-21: still managed, no longer tagged `claude_vms`.

**Inventory-only (0)** — `fin` 423 was the last, and it left the category by being rebuilt.

The bpg provider types `disk.size` as *"The disk size in gigabytes"* and rejects a fraction outright
(`Attribute must be a whole number, got 38.5`, confirmed by plan on 2026-08-01). Five Gen A VMs had
fractional disks. Three were stopped, so their disks were grown to the next whole GiB — 222
38.5→39, 224 17.5→18, 226 13.5→14, half a gigabyte each on `fast10` — and they adopted cleanly.

**Growing a disk is irreversible**: neither Proxmox nor ZFS can shrink one. That is why it was done
only on powered-off VMs — except `ai`, whose disk was grown online (89.5 → 90 GiB) and then
converged on the 8003 shape during a planned window.

Disks also grow by hand after adoption: 222's root to 120 GiB, 224's to 48 GiB and 428's to 160 GiB
by 2026-12-07. The record then follows the machine, as in #2: a plan that proposes the smaller size
is stale config, never a change to apply, and the provider refuses the shrink anyway.

`fin` 423 was the last one left at 104.5 GiB. It was rebuilt from template 8003 on 2026-08-22 onto a
whole 32 GiB disk, so the computed filter adopted it with no code change — which is what that filter
was for. It is Gen C: the 8003 era, which restores cloud-init on the Gen B hardware shape.

**Out of scope entirely** — `327 win` (Windows Server 2025 on OVMF with a TPM; modelling
`efi_disk`/`tpm_state` to import it risks rebuilding a machine Tofu buys nothing for), and templates
`8001`/`8002`/`8003`. 327 was retired on 2026-12-10 (unused, licence expiring) and is destroyed
by hand on or after 2026-12-24: `qm destroy 327 --purge`, no `vms.tf` entry to remove. The golden
template 8003 was built by hand on purpose: a template is built once and cloned forever, so describing it in Tofu would be ceremony around a one-off. **Clones** are what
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

1. **Watch the memory ceiling.** Sizing `fin` to 32 GiB took the node to 280 GiB committed against
   314 GiB of RAM, with ARC capped at 32 GiB on top. Committed is not used, so it holds — but the
   next 32 GiB guest does not fit, and `fin` still runs 2 cores.
2. **Give OPNsense a read-only API key**, and teach `new_vm.py` to ask it. It is the only authority
   on the DHCP pool and the static mappings, and it is the one check the builder cannot make — so
   the last word on "is this address free" is still a human opening the OPNsense UI.
3. **Back up the state file.** It is local and gitignored. From here `tofu apply` can modify real
   VMs, and `prevent_destroy` is the only thing between a bad edit and a deleted machine.
