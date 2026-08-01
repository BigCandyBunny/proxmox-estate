terraform {
  required_version = ">= 1.5.0" # `import` blocks

  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "~> 0.66"
    }
  }
}
