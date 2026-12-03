#!/usr/bin/env bash
set -euo pipefail
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
delivery=$1

if ! command -v helm >/dev/null; then
  version=v3.18.6
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  archive="helm-$version-linux-amd64.tar.gz"
  curl -fsSL --retry 3 "https://get.helm.sh/$archive" -o "$work/$archive"
  checksum=$(curl -fsSL "https://get.helm.sh/$archive.sha256sum" | awk '{print $1}')
  printf '%s  %s\n' "$checksum" "$work/$archive" | sha256sum --check
  tar xzf "$work/$archive" -C "$work"
  install -m755 "$work/linux-amd64/helm" /usr/local/bin/helm
fi

helm repo add kedacore https://kedacore.github.io/charts --force-update
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update
helm repo update
helm upgrade --install keda kedacore/keda --version 2.21.1 \
  -n keda --create-namespace --wait --timeout 10m
helm upgrade --install metrics prometheus-community/kube-prometheus-stack --version 93.11.0 \
  -n monitoring --create-namespace -f "$delivery/cloud/person4-data-monitoring/monitoring/values.yaml" \
  --wait --timeout 15m
