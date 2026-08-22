@~/.claude/house/python.md        uv-only, ruff/pyright/pytest, style, the silent-success bug class
@~/.claude/house/git.md           commit format, never mention AI, README sync
@~/.claude/house/verification.md  evidence before assertions

# proxmox-estate

## 1. What this repo is

The OpenTofu description of the VM estate on `pve.justresults.no` (192.0.2.11), a single PVE
9.1.7 node. Written 2026-08-01 against the estate **as it actually is**, not as it was assumed to
be. Eight VMs are adopted and tagged; two remain inventory-only.

It does not create VMs — they all existed first. It exists for two things:

1. **The inventory.** `tofu output -json ansible_inventory` is the machine-readable estate map.
2. **The record.** Two generations of VM built a year apart, described in one place, so drift is
   visible rather than anecdotal.

Tofu owns **existence and shape**; Ansible (in `claude-vm-standard`) owns runtime state and
patching. Keeping those apart is deliberate — putting patching in Tofu gives one machine two
sources of truth.

"Done" is `tofu plan` reporting `No changes. Your infrastructure matches the configuration.` A plan
that wants to *create* something is the loudest possible signal that state was lost — see below.

## 2. Layout and commands

```
vms.tf  imports.tf  variables.tf  outputs.tf  providers.tf  versions.tf
scripts/apply.sh          # wraps tofu apply, then backs up state
scripts/backup_state.py   # copies terraform.tfstate to TrueNAS (stdlib only)
scripts/new_vm.py         # builds a VM from its local.vms entry, then proves it
tests/test_backup_state.py  tests/test_new_vm.py
```

```bash
tofu plan                          # must say "No changes."
./scripts/apply.sh                 # apply + state backup in one step
./scripts/backup_state.py          # after a manual apply
./scripts/backup_state.py --list   # show existing backups
./scripts/new_vm.py describe 423   # a live VM as a local.vms entry
./scripts/new_vm.py create fin --dry-run   # build what the record describes
python3 -m pytest tests/ -v        # see the deviation in §3
```

## 3. State is the whole risk

`terraform.tfstate` is the **only** record of which VMs Tofu owns. Lose it and every VM must be
re-imported by hand — and until that happens `tofu apply` reads them all as absent and tries to
**create** them against VMIDs that already exist. `prevent_destroy` does not help: it guards
deletion, not creation.

State stays gitignored — it holds cipassword hashes and SSH keys in clear, so this repo is not the
backup. It is copied to the TrueNAS box that holds the vzdump archives. **`tofu apply` bypasses the
backup**; use `scripts/apply.sh`, or run `backup_state.py` yourself immediately afterwards.

## 4. Deviations from the house rules

> **overrides `house/python.md`: no `uv`, no `pyproject.toml`, stdlib only.**
> `scripts/backup_state.py` is invoked as `./scripts/backup_state.py` by `scripts/apply.sh` and by
> hand during recovery — exactly the moments when a virtualenv may not exist or may be the thing
> that broke. It is stdlib-only and shebang-run on purpose, so `uv run --frozen` does not apply and
> tests run under plain `python3 -m pytest`. Keep the stdlib-only constraint: adding a third-party
> import silently re-introduces the dependency this avoids.

Ruff and pyright still apply to the Python that is here.
