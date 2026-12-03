output "project_id" {
  value = var.project_id
}

output "region" {
  value = var.region
}

output "network_name" {
  value = google_compute_network.private.name
}

output "network_id" {
  value = google_compute_network.private.id
}

output "subnet_name" {
  value = google_compute_subnetwork.private.name
}

output "subnet_cidr" {
  value = google_compute_subnetwork.private.ip_cidr_range
}

output "vm_names" {
  value = [for vm in google_compute_instance.node : vm.name]
}

output "vm_private_ips" {
  value = {
    for key, vm in google_compute_instance.node :
    key => vm.network_interface[0].network_ip
  }
}

output "vm_zones" {
  value = {
    for key, vm in google_compute_instance.node :
    key => vm.zone
  }
}

output "service_account_email" {
  value = google_service_account.node.email
}

output "ssh_commands" {
  value = {
    for key, vm in google_compute_instance.node :
    key => "gcloud compute ssh ${vm.name} --zone=${vm.zone} --project=${var.project_id} --tunnel-through-iap"
  }
}
