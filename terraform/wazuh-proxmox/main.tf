provider "proxmox" {
  endpoint = var.proxmox_endpoint
  # Credentials come from PROXMOX_VE_API_TOKEN (preferred) in the operator shell.
  # Nothing secret belongs in this directory.
}

resource "proxmox_virtual_environment_vm" "wazuh" {
  name      = var.vm_name
  node_name = var.node_name
  vm_id     = var.vm_id
  tags      = ["wazuh", "security", "managed-by-terraform"]

  # Detection-only phase: the VM must come up after a host reboot, but Proxmox HA
  # is intentionally not configured (single-instance stateful service).
  on_boot         = true
  stop_on_destroy = true
  protection      = true # blocks accidental destroy until set to false in a reviewed change

  machine       = "q35"
  bios          = "ovmf"
  scsi_hardware = "virtio-scsi-single"

  agent {
    enabled = true
  }

  cpu {
    cores = var.cpu_cores
    type  = "x86-64-v2-AES"
  }

  memory {
    dedicated = var.memory_mb
    floating  = 0 # no ballooning: the indexer heap is sized from installed RAM
  }

  efi_disk {
    datastore_id = var.datastore_id
    type         = "4m"
  }

  disk {
    interface    = "scsi0"
    datastore_id = var.datastore_id
    import_from  = var.cloud_image_file_id
    size         = var.os_disk_gb
    discard      = "on"
    iothread     = true
    ssd          = true
  }

  disk {
    interface    = "scsi1"
    datastore_id = var.datastore_id
    size         = var.data_disk_gb
    discard      = "on"
    iothread     = true
    ssd          = true
  }

  disk {
    interface    = "scsi2"
    datastore_id = var.datastore_id
    size         = var.archive_disk_gb
    discard      = "on"
    iothread     = true
    ssd          = true
  }

  network_device {
    bridge  = var.bridge
    vlan_id = var.vlan_id
  }

  initialization {
    datastore_id = var.datastore_id

    ip_config {
      ipv4 {
        address = var.ipv4_address
        gateway = var.ipv4_gateway
      }
    }

    dns {
      servers = var.dns_servers
    }

    user_account {
      username = "wazuhadmin"
      keys     = var.ssh_public_keys
    }
  }

  operating_system {
    type = "l26"
  }

  lifecycle {
    ignore_changes = [
      # The cloud image import happens once; later drift in the source must not recreate the VM.
      disk[0].import_from,
    ]
  }
}
