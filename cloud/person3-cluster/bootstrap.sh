#!/usr/bin/env bash
set -euo pipefail
# Token arrives through SSH stdin and is never part of the remote command line.
read -r K3S_TOKEN
export K3S_TOKEN
join_address=$1
private_ip=$2
version=$3

if systemctl is-active --quiet k3s; then
  installed=$(k3s --version | head -n1 | awk '{print $3}')
  [[ "$installed" == "$version" ]] || { echo "Existing K3s version differs: $installed" >&2; exit 1; }
  exit 0
fi

curl -fsSL --retry 4 https://get.k3s.io -o /tmp/story-install-k3s
flags=(server --node-ip "$private_ip" --disable traefik --disable servicelb --secrets-encryption)
if [[ "$join_address" == first ]]; then
  flags+=(--cluster-init)
else
  flags+=(--server "https://$join_address:6443")
fi
INSTALL_K3S_VERSION="$version" bash /tmp/story-install-k3s "${flags[@]}"
