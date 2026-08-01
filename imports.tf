# Adoption, not creation.
#
# Without these blocks the first `tofu plan` reads eleven VMs as absent and
# proposes to CREATE them — against VMIDs that already exist. That is the single
# most dangerous state this repo can be in, so the import blocks live beside the
# resources rather than in a runbook someone might not read.
#
# The bpg provider's VM import id is "<node>/<vmid>".
#
# Expect the first plan after import to show diffs. Those are not drift to apply
# away: they are places where this file does not yet describe the machine
# accurately. Fix the HCL until the plan is empty. Never reconcile by applying.

import {
  for_each = local.managed
  to       = proxmox_virtual_environment_vm.estate[each.key]
  id       = "${var.node_name}/${each.value.vm_id}"
}
