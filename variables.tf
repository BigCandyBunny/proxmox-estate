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
