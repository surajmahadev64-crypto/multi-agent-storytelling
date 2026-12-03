#!/usr/bin/env bash
set -euo pipefail
image=$1
host=${image%%/*}
apt-get -qq update
DEBIAN_FRONTEND=noninteractive apt-get -qq install -y docker.io
token=$(curl -fsS -H 'Metadata-Flavor: Google' \
  http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
docker_dir=$(mktemp -d)
export DOCKER_CONFIG="$docker_dir"
trap 'rm -rf "$docker_dir"' EXIT
printf '%s' "$token" | docker login -u oauth2accesstoken --password-stdin "$host"
docker build -t "$image" "$2"
docker push "$image"
