variable "lan_prefix" {
  description = <<-EOT
    First three octets of the LAN. A fact about the control node, not the code:
    when unset it is read from ~/.config/lan-prefix (scripts/lan.py reads the
    same file). The repo is public; the prefix is not.
  EOT
  type        = string
  default     = null

  validation {
    condition     = var.lan_prefix == null || trimspace(coalesce(var.lan_prefix, " ")) == "" || can(regex("^\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}$", trimspace(var.lan_prefix)))
    error_message = "lan_prefix must be exactly three octets, like 192.0.2."
  }
}

variable "endpoint" {
  description = "PVE API endpoint. Single node; there is no cluster. Default: https://<prefix>.11:8006/"
  type        = string
  default     = null
}

variable "api_token" {
  description = <<-EOT
    Full PVE API token, "user@realm!tokenid=secret". Read from the environment,
    never committed:  export PROXMOX_VE_API_TOKEN='api-user@pam!homelab_II=<uuid>'
    The token id alone is not a credential; the secret is shown once at creation.
  EOT
  type        = string
  sensitive   = true
  default     = null # provider falls back to PROXMOX_VE_API_TOKEN
}

variable "node_name" {
  description = "The single PVE node."
  type        = string
  default     = "pve"
}

variable "gateway" {
  description = "Default gateway for statically addressed VMs. Default: <prefix>.1 (OPNsense)"
  type        = string
  default     = null
}

locals {
  # try(): a CI runner has no such file, and `tofu validate` must still pass
  # there (the variable is unknown during validate, so nothing below fires).
  # On a plan, an absent, empty or malformed prefix reaches the file() call
  # whose "path" is the instruction: HCL has no raise, and that error message
  # is the one that names the fix. There is no fallback prefix, because the
  # fallback was the real one.
  _lan_prefix_given = trimspace(coalesce(var.lan_prefix, " ")) != "" ? trimspace(var.lan_prefix) : try(trimspace(file(pathexpand("~/.config/lan-prefix"))), "")
  lan_prefix = (
    can(regex("^\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}$", local._lan_prefix_given))
    ? local._lan_prefix_given
    : file("[no usable LAN prefix] write exactly three octets to ~/.config/lan-prefix, or set TF_VAR_lan_prefix")
  )
  endpoint = coalesce(var.endpoint, "https://${local.lan_prefix}.11:8006/")
  gateway  = coalesce(var.gateway, "${local.lan_prefix}.1")
}

variable "ssh_public_key" {
  description = "Public key seeded into cloud-init on Gen A VMs."
  type        = string
  default     = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINdvri7keqzhxJCZuqiGSsZgDOFy2vFLENIwPzp/vM0m leifnaess@Leifmini.home"
}

variable "pve_root_public_key" {
  description = <<-EOT
    The PVE node's root key, baked into golden template 8003 at build time and
    therefore present on every clone of it beside leif's own. Declared so the
    config matches the guest; it is a public key, not a credential.
  EOT
  type        = string
  default     = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQDHv6IerWDt2iGrBjhaYnM99WdNEqJnjccP4PxweNQwHRec7BHSplhBdiY7ov/kqyoaRHnl0dtVIVcClxXPCiw+r5MiVpIkD3Z9lSLLkHLTm3aTBa+ySiLZDKJ3NTCOoy7fJ9fT8YWPMKEUmMNaQMZtUxTcWoCH1vcA0ZkBrf1/BzFYb7QHNLfvYwfpGIJVss3rpuL3cuJrEXbjeUf36w4gndTkk3zd1GI82eW48GSC9J1SVxfyRiu5szkhBiI6AtGatnIr0d2DE5hWQq8sdw0IwDS0+gcPrYU4DhvWrdfcodyO0EXp6vrn4YoX7lluMxvfGBMLzcRqQRMUyaRmXOEiTNqDVaVRiawPJLL0ht5WPdjZmNM6+5bj3ByUpqtj7nOlyQPLWUsRCQlURuIXUxq9cWLn2hdgg/8TIki4vAAJzTNCblvmrg6nxURvDr6MHCTidBAHPZgnAJYH89yb1+1YN18SAcew2zHAS2/msQwFK2n6FOW4ag2FRaUOv3wYxvp+zD4SSbjBUAKo4gR/6l9b3iN+BPDETcPw75sya9Nd3mAOuCQWQE4/6i8JEsMGjL+aO9e7Ap3V3sGsqzdx26hL1AYR5MK7i20CEcKteUfi4kgDkKapiedNn0gjv0rxRYIBHNU3zyaCB/UZM8sZlSN185CShmIBAZRWKmvMKcMiyw== root@pve"
}
