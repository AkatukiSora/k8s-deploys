variable "proxmox_endpoint" {
  description = "Proxmox VE API URL, e.g. https://node1.example:8006/. Supplied through PROXMOX_VE_ENDPOINT or tfvars."
  type        = string
}

variable "node_name" {
  description = "Proxmox node that runs the Wazuh VM."
  type        = string
  default     = "node1"
}

variable "vm_id" {
  description = "VMID for the Wazuh server VM. Pick a free one (get_cluster_nextid)."
  type        = number
}

variable "vm_name" {
  type    = string
  default = "wazuh-server"
}

variable "cpu_cores" {
  description = "vCPU count. 4 is the documented minimum; 6 leaves room for indexer + manager + dashboard on one host."
  type        = number
  default     = 6
}

variable "memory_mb" {
  description = "RAM in MiB. The installer sets the indexer heap to RAM/4 on all-in-one; 16 GiB gives a 4 GiB heap, the minimum Wazuh documents for the vulnerability feed load."
  type        = number
  default     = 16384
}

variable "datastore_id" {
  description = "Datastore for VM disks (shared Ceph RBD)."
  type        = string
  default     = "ceph_rbd"
}

variable "os_disk_gb" {
  description = "OS + /var/wazuh-manager (about 8 GB vulnerability feed right after install)."
  type        = number
  default     = 60
}

variable "data_disk_gb" {
  description = "Wazuh indexer data (/var/lib/wazuh-indexer), mounted by the runbook."
  type        = number
  default     = 250
}

variable "archive_disk_gb" {
  description = "Manager archives and local snapshot staging (/srv/wazuh-archive)."
  type        = number
  default     = 100
}

variable "bridge" {
  description = "Bridge or SDN VNet that agents and the operator network can reach. Confirm before apply; see docs/wazuh/README.md."
  type        = string
  default     = "infra"
}

variable "vlan_id" {
  description = "VLAN tag, or null when the bridge or VNet is already untagged."
  type        = number
  default     = null
}

variable "cloud_image_file_id" {
  description = "Ubuntu 24.04 cloud image already stored on a Proxmox datastore, e.g. cephfs:import/noble-server-cloudimg-amd64.qcow2."
  type        = string
}

variable "ipv4_address" {
  description = "Static address in CIDR form. Agents and operators use this address; reserve it."
  type        = string
}

variable "ipv4_gateway" {
  type = string
}

variable "dns_servers" {
  type = list(string)
}

variable "ssh_public_keys" {
  description = "Operator public keys for the initial admin user."
  type        = list(string)
}
