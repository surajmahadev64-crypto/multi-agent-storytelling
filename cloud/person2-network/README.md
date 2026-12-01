# Person 2 — Network, VMs and Private Access

This folder contains Person 2's infrastructure configuration for the multi-agent storytelling project.

## Responsibilities

- Create a private GCP VPC and subnet.
- Create three private VMs across three zones.
- Configure Cloud NAT for outbound connectivity.
- Configure firewall rules and IAP SSH access.
- Test VM-to-VM connectivity and VM recovery.
- Share actual infrastructure details with Persons 3 and 4.

## Terraform files

See the `terraform/` folder for infrastructure configuration.

## Important

No GCP resources should be created until the cloud team supplies the project ID, region, permissions and billing approval.

Actual VM IP addresses and connectivity test results must be recorded in `HANDOFF.txt` after deployment.

Person 4 owns the Cloud SQL private service connection.
