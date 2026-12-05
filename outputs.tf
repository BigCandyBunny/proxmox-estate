# The actual payoff. Not the VMs — the inventory.
#
# ansible/inventory.ini is maintained by hand and silently lies the moment
# reality diverges: it listed .22-.24 for a year after those VMs changed. Derived
# from a tag, "which machines get the standard" becomes a fact about the estate
# rather than a file someone remembered to update.
#
# Consume with:  tofu output -json ansible_inventory | ./scripts/tofu-inventory.py

output "ansible_inventory" {
  description = "Dynamic Ansible inventory, grouped by Proxmox tag."
  value = {
    claude_vms = {
      hosts = {
        for k, v in local.vms : "vm-${v.vm_id}" => {
          ansible_host = "${local.lan_prefix}.${substr(tostring(v.vm_id), 1, 2)}"
          ansible_user = "leif"
        } if v.claude_vm
      }
      vars = {
        ansible_python_interpreter = "/usr/bin/python3"
      }
    }
  }
}

output "estate" {
  description = "Every managed VM, for eyeballing against `qm list`."
  value = {
    for k, v in local.vms : k => {
      vm_id      = v.vm_id
      generation = v.generation
      cores      = v.cores
      memory_mb  = v.memory
      disks      = length(v.disks)
      claude_vm  = v.claude_vm
    }
  }
}

output "unmanaged" {
  description = "VMIDs on the node that this configuration deliberately does not own."
  value       = local.unmanaged_vmids
}

# The record, machine-readable, so a script can build what it describes.
#
# `scripts/new_vm.py create <name>` reads intent from here rather than parsing
# HCL, which keeps exactly one place a VM is described — and it is the place
# `tofu plan` already checks. A spec that lived anywhere else could disagree
# with the resource silently, which is the failure inventory.ini had.
#
# Unlike `estate`, this is the whole map: the builder needs the disks, the MAC
# and the dns block, not a summary.
output "vm_specs" {
  description = "local.vms verbatim, for scripts/new_vm.py."
  value       = local.vms
}
