terraform {
  required_version = ">= 1.5.0"
  backend "local" {}
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

variable "project_id" { type = string }
variable "region" { type = string }
variable "network_id" { type = string }
variable "instance_name" {
  type    = string
  default = "story-postgres"
}
variable "database_tier" {
  type    = string
  default = "db-custom-1-3840"
}

provider "google" {
  project = var.project_id
  region  = var.region
}

resource "google_compute_global_address" "database_range" {
  project       = var.project_id
  name          = "${var.instance_name}-services"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 20
  network       = var.network_id
}

resource "google_service_networking_connection" "database" {
  network                 = var.network_id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.database_range.name]
}

resource "google_sql_database_instance" "database" {
  project             = var.project_id
  name                = var.instance_name
  region              = var.region
  database_version    = "POSTGRES_16"
  deletion_protection = false
  depends_on          = [google_service_networking_connection.database]

  settings {
    edition           = "ENTERPRISE"
    tier              = var.database_tier
    availability_type = "REGIONAL"
    disk_size         = 10
    disk_type         = "PD_SSD"

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      transaction_log_retention_days = 7
      backup_retention_settings {
        retained_backups = 7
      }
    }

    ip_configuration {
      ipv4_enabled       = false
      private_network    = var.network_id
      allocated_ip_range = google_compute_global_address.database_range.name
      ssl_mode           = "ENCRYPTED_ONLY"
    }
  }
}

resource "google_sql_database" "story" {
  project  = var.project_id
  instance = google_sql_database_instance.database.name
  name     = "story"
}

resource "random_password" "database" {
  length  = 36
  special = false
}

resource "google_sql_user" "story" {
  project  = var.project_id
  instance = google_sql_database_instance.database.name
  name     = "story"
  password = random_password.database.result
}

output "database_url" {
  value      = "postgresql://story:${random_password.database.result}@${google_sql_database_instance.database.private_ip_address}:5432/story?sslmode=require"
  sensitive  = true
  depends_on = [google_sql_database.story, google_sql_user.story]
}

output "instance_name" {
  value = google_sql_database_instance.database.name
}
