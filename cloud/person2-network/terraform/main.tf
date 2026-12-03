resource "google_compute_network" "private" {
  name                    = var.network_name
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

resource "google_compute_subnetwork" "private" {
  name                     = var.subnet_name
  region                   = var.region
  network                  = google_compute_network.private.id
  ip_cidr_range            = var.subnet_cidr
  private_ip_google_access = true
}

resource "google_compute_router" "nat" {
  name    = "story-nat-router"
  region  = var.region
  network = google_compute_network.private.id
}

resource "google_compute_router_nat" "private" {
  name                               = "story-private-egress-nat"
  router                             = google_compute_router.nat.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "LIST_OF_SUBNETWORKS"

  subnetwork {
    name                    = google_compute_subnetwork.private.self_link
    source_ip_ranges_to_nat = ["ALL_IP_RANGES"]
  }
}

resource "google_compute_firewall" "iap_ssh" {
  name          = "story-allow-iap-ssh"
  network       = google_compute_network.private.name
  direction     = "INGRESS"
  source_ranges = ["35.235.240.0/20"]
  target_tags   = ["story-node"]

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

resource "google_compute_firewall" "internal" {
  name          = "story-allow-internal-subnet"
  network       = google_compute_network.private.name
  direction     = "INGRESS"
  source_ranges = [var.subnet_cidr]
  target_tags   = ["story-node"]

  allow {
    protocol = "all"
  }
}

resource "google_service_account" "node" {
  account_id   = var.node_service_account_id
  display_name = "Multi-agent storytelling node identity"
}

resource "google_project_iam_member" "node_logging" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.node.email}"
}

resource "google_project_iam_member" "node_monitoring" {
  project = var.project_id
  role    = "roles/monitoring.metricWriter"
  member  = "serviceAccount:${google_service_account.node.email}"
}

resource "google_project_iam_member" "vertex_ai_user" {
  count   = var.grant_vertex_ai_user ? 1 : 0
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.node.email}"
}

resource "google_project_iam_member" "artifact_registry_reader" {
  count   = var.artifact_registry_project_id == "" ? 0 : 1
  project = var.artifact_registry_project_id
  role    = "roles/artifactregistry.reader"
  member  = "serviceAccount:${google_service_account.node.email}"
}

locals {
  nodes = {
    story-node-1 = var.zones[0]
    story-node-2 = var.zones[1]
    story-node-3 = var.zones[2]
  }
}

resource "google_compute_instance" "node" {
  for_each = local.nodes

  depends_on = [google_compute_router_nat.private]

  lifecycle {
    precondition {
      condition     = startswith(each.value, "${var.region}-")
      error_message = "Each VM zone must belong to the selected region."
    }
  }

  name         = each.key
  machine_type = var.machine_type
  zone         = each.value
  tags         = ["story-node"]

  boot_disk {
    initialize_params {
      image = "projects/ubuntu-os-cloud/global/images/family/ubuntu-2204-lts"
      size  = var.boot_disk_size_gb
      type  = "pd-balanced"
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.private.self_link
  }

  service_account {
    email  = google_service_account.node.email
    scopes = ["https://www.googleapis.com/auth/cloud-platform"]
  }

  metadata = {
    enable-oslogin         = "TRUE"
    block-project-ssh-keys = "TRUE"
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  scheduling {
    automatic_restart   = true
    on_host_maintenance = "MIGRATE"
  }

  deletion_protection = false
}
