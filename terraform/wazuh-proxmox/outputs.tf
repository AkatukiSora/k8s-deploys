output "vm_id" {
  value = proxmox_virtual_environment_vm.wazuh.vm_id
}

output "ipv4_address" {
  value = var.ipv4_address
}
