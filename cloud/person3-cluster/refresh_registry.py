"""Refresh a short-lived registry secret from the VM's attached Google identity."""
import base64
import json
import subprocess
import sys
from urllib.request import Request, urlopen

host = sys.argv[1]
request = Request(
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
    headers={"Metadata-Flavor": "Google"},
)
with urlopen(request, timeout=10) as response:
    token = json.load(response)["access_token"]
auth = base64.b64encode(f"oauth2accesstoken:{token}".encode()).decode()
config = {"auths": {host: {"auth": auth}}}
secret = {
    "apiVersion": "v1", "kind": "Secret",
    "metadata": {"name": "registry", "namespace": "story"},
    "type": "kubernetes.io/dockerconfigjson",
    "data": {".dockerconfigjson": base64.b64encode(json.dumps(config).encode()).decode()},
}
subprocess.run(["k3s", "kubectl", "apply", "-f", "-"],
               input=json.dumps(secret).encode(), check=True, stdout=subprocess.DEVNULL)
