variable "project_id" {
  description = "GCP project ID supplied by the cloud team."
  type        = string
}

variable "region" {
  description = "GCP region supplied by the cloud team."
  type        = string
}

variable "zones" {
  description = "Three available zones in the selected region."
  type        = list(string)

  validation {
    condition     = length(var.zones) == 3 && length(distinct(var.zones)) == 3
    error_message = "Provide exactly three distinct zones."
  }
}

variable "machine_type" {
  type    = string
  default = "e2-standard-2"
}

variable "boot_disk_size_gb" {
  type    = number
  default = 30
}

variable "network_name" {
  type    = string
  default = "story-private-vpc"
}

variable "subnet_name" {
  type    = string
  default = "story-private-subnet"
}

variable "subnet_cidr" {
  type    = string
  default = "10.40.0.0/24"
}

variable "node_service_account_id" {
  type    = string
  default = "story-node"
}

variable "artifact_registry_project_id" {
  type    = string
  default = ""
}

variable "grant_vertex_ai_user" {
  type    = bool
  default = false
}
