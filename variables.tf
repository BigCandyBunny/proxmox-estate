variable "endpoint" {
  description = "PVE API endpoint. Single node; there is no cluster."
  type        = string
  default     = "https://192.0.2.11:8006/"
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
  description = "Default gateway for statically addressed VMs."
  type        = string
  default     = "192.0.2.1"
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
