# Decommission `nfs` — VMID 226 / 192.0.2.26

Written 2026-08-17. **Irreversible: destroys 14 GiB `fast10` + 50 GiB `tank10`.** Stop for approval
before Phase 2.

## Target — confirmed against the inventory

| | |
| --- | --- |
| Name | `nfs` |
| VMID | **226** |
| IP | **192.0.2.26** |
| Status | `stopped` |
| Tags | `tofu` (`claude_vms` removed by hand 2026-08-17 — see Phase 1, it is drift) |
| Tofu | `proxmox_virtual_environment_vm.estate["nfs"]`, `vms.tf:51-65`, in state |

**Not `192.0.2.24`.** That is `jesse`, VMID 224, running, and out of scope.

## Why it is blocked today

- `vms.tf:413-416` — `prevent_destroy = true` on the `estate` resource. README:85: "Destroying a VM
  requires deleting that line first — a code change with a diff and a reviewer, not a plan side
  effect." It is resource-wide, not per-instance, so it must come off for the apply and go straight
  back on.
- `vms.tf:278` — `tags = sort(concat(["tofu"], each.value.claude_vm ? ["claude_vms"] : []))` with
  `claude_vm = true` at `vms.tf:59`. The manual untag is drift; any apply restores `claude_vms` and
  `.26` re-enters the deploy target list.

## Pre-checks — done, read-only

| Check | Result |
| --- | --- |
| Hosts with an active `.26` fstab entry | **0** of 9 (`.16 .20 .21 .22 .24 .25 .28 .29 .30`) |
| Hosts with `.26` currently mounted | **0** of 9 |
| PVE node `192.0.2.11` fstab / mount | **0** / **0** |
| Backup storage depends on `.26`? | **No** — `proxmox_backup` is NFS from `192.0.2.108` (TrueNAS) |
| vzdump backups of 226 | **12**, latest `vzdump-qemu-226-2026_08_16-21_22_46.vma.zst`, 4.58 GB |
| Hermes on `.25` references `.26`? | none in `config.yaml`, `.env`, `cron/jobs.json` |
| trade-flow references `.26` | `.env.example`, `tests/integration/conftest.py` — documented **stale and wrong** in `trade-flow-env-and-ports.md:21`; the real DB is local `tradeflow` at `/mnt/data/pg16` |
| Live code reference | **1** — `claude-vm-standard/ansible/scripts/estate-watchdog.sh:62` hardcodes `192.0.2.26` in `CLAUDE_HOSTS`; fixed in Phase 3 |

## Assumptions — resolved 2026-08-17 by booting the VM and inspecting

1. **Still open.** No machine that is currently powered off mounts the export. Only hosts that
   answered SSH could be checked. No NFS or Postgres client was connected while it ran.
2. **WRONG, and inverted.** The 50 GiB `tank10` disk (`/var/lib/mysql-data`) is the near-empty one —
   219 MB of stale Oct-2025 MySQL/Postgres remnants. The live data was `ib_trading_data`
   (PostgreSQL 16, **1027 MB**) at `/var/lib/postgresql/16/main` on the **13 GiB root disk**:
   `bars_5min` **4,913,847** rows (2022-07-13 → 2025-11-26, 119 symbols), `bars_daily` **61,242**,
   `symbols` 120. Collection stopped 2025-11-27 with two `failed` download_sessions.
3. **Resolved.** Only live reference is `estate-watchdog.sh:62` (Phase 3).

**Two things nearly hid the data.** `pg_stat_user_tables.n_live_tup` read **0 for every table** — they
have never been vacuumed or analyzed, so the stats were never collected; the real `count(*)` is 4.9M.
And the export job has written **4,708 files, every one 0 bytes** ("No data / No symbols"), because
`/usr/local/bin/ib-data-exporter.sh` queries **`mysql`** while MySQL is inactive and the data is in
PostgreSQL. Either signal alone said "empty VM". Both were wrong.

`ib-data-exporter.sh:6-7` also carries a plaintext DB password (`ib_trader` / `SecureIBPassword123!`).
Worth confirming it is not reused elsewhere before the VM goes.

## Phase 0 — preserve the data ✅ DONE 2026-08-17

```
.26  sudo -u postgres pg_dump -Fc -d ib_trading_data -f /tmp/ib_trading_data_20260817.dump   # 96 MB
     md5 3972f0259263b45ebf8d5c4a1e7d1b1a
.22  /mnt/data/archive/ib_trading_data_20260817.dump   md5 identical, 7 tables
     restored to db `ib_trading_data_archive`:
       bars_5min 4913847 · bars_daily 61242 · symbols 120 · download_sessions 15 · quotes_realtime 0
```

Row-for-row identical to `.26`. The dump is proven restorable, not merely written.

**Price basis verified compatible.** 1,146 of 1,170 overlapping bars (GOOGL/MSFT/NVDA, 2024-06-03→07)
are byte-identical across the two databases — same OHLCV, `wap`, `trade_count`. Both are raw TRADES,
so a merge cannot corrupt the dividend-adjustment contract on basis grounds. The 24 differences all
favour `.22`: one bar `.26` snapshotted early (close 173.21 vs 173.22) and 24 bars `.26` lacks.

## Phase 1 — code change, `proxmox-estate` (reviewable, destroys nothing)

Branch `chore/decommission-vm-226`.

1. Delete the `nfs` block, `vms.tf:51-65`.
2. Delete `prevent_destroy = true`, `vms.tf:416`.
3. `./scripts/backup_state.py` — state to TrueNAS before anything.
4. `tofu plan`

**Gate — the plan must read exactly `0 to add, 0 to change, 1 to destroy`, and the single destroy
target must be `proxmox_virtual_environment_vm.estate["nfs"]`.** Anything else: stop, restore
`prevent_destroy`, and report. README:80 — never reconcile by applying.

## Phase 2 — apply (irreversible)

```bash
./scripts/apply.sh            # backs up state, applies, backs up again
```

Then immediately:

5. Restore `prevent_destroy = true` at `vms.tf:416`.
6. `tofu plan` → must be `0 to add, 0 to change, 0 to destroy`.
7. Commit both steps, PR, merge.

**Rollback**, until the disks are reclaimed by ZFS:
`qmrestore proxmox_backup:backup/vzdump-qemu-226-2026_08_16-21_22_46.vma.zst 226`, then re-add the
`nfs` block and `tofu import` it back.

## Phase 3 — drop the last live reference, `claude-vm-standard`

Branch `chore/drop-vm-226-from-watchdog`. Remove `192.0.2.26` from `CLAUDE_HOSTS`,
`ansible/scripts/estate-watchdog.sh:62`. `make check`, PR, Gate green, merge.

Without this the 06:40 daily watchdog reports `.26` unreachable every morning — a permanent red that
trains you to ignore the watchdog.

## Verification

```bash
ssh root@192.0.2.11 'qm list | grep -c 226'                      # expect 0
cd ~/projects/proxmox-estate && tofu plan                          # expect 0/0/0
cd ~/projects/claude-vm-standard && ./ansible/scripts/preflight.sh # expect ALL PASS, 8 hosts
cd ansible && ansible-playbook verify.yml                          # expect failed=0, changed=0
./scripts/estate-watchdog.sh --dry-run                             # no .26 row
```

## Alternative, if you would rather not disarm the guard

`tofu state rm 'proxmox_virtual_environment_vm.estate["nfs"]'`, remove the block, then
`qm destroy 226` by hand. `prevent_destroy` is never lifted, so the other 8 VMs keep their guard
throughout. Cost: the destruction is outside Tofu's record, against the convention in README:85.
