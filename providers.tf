provider "proxmox" {
  endpoint = local.endpoint

  # api-user@pam!homelab_II. Privilege separation is off, so the token carries
  # the user's rights: PVEVMAdmin on / and PVEDatastoreUser on /storage as of
  # 2026-08-01 — enough to create, clone, configure and destroy VMs, and nothing
  # else. Administrator was considered and rejected: with privsep off the token
  # *is* those rights, so a leaked secret would be datacenter-wide control.
  #
  # Never put the secret in this repo. Export it instead:
  #   export PROXMOX_VE_API_TOKEN='api-user@pam!homelab_II=<uuid>'
  api_token = var.api_token

  # The PVE cluster CA is self-signed and not in the system trust store.
  insecure = true

  # Some operations (file uploads, certain disk imports) fall back to SSH. Left
  # unconfigured deliberately: everything this file does today goes over the API,
  # and adding an SSH path would widen the blast radius for no current gain.
}
