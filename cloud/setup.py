"""Review locally or operate Persons 3–4 on the existing Person 2 hosts."""
import argparse
import base64
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
CLOUD = ROOT / "cloud"
CLUSTER = CLOUD / "person3-cluster"
DATA = CLOUD / "person4-data-monitoring"
PRIVATE = ROOT / ".local" / "cloud"
K3S_VERSION = "v1.37.2+k3s1"
K = "sudo k3s kubectl"
sys.path.insert(0, str(CLUSTER))
from render import ROLES, monitors, namespace, schema, workloads


def run(command, *, capture=False, data=None):
    result = subprocess.run(command, input=data, check=True,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.decode().strip() if capture else None


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")
    path.chmod(0o600)


def review():
    """No cloud credentials, cloud configuration or deployment commands are used."""
    PRIVATE.mkdir(parents=True, exist_ok=True)
    for folder in (ROOT / "app", CLOUD):
        for path in folder.rglob("*.py"):
            compile(path.read_text(), str(path), "exec")
    for path in CLUSTER.glob("*.sh"):
        run(["bash", "-n", str(path)])
    for folder in (CLOUD / "person2-network/terraform", CLUSTER / "terraform", DATA / "terraform"):
        run(["terraform", f"-chdir={folder}", "fmt", "-check"])
        run(["terraform", f"-chdir={folder}", "init", "-backend=false", "-input=false", "-no-color"])
        run(["terraform", f"-chdir={folder}", "validate", "-no-color"])
    image = "example.invalid/story:review"
    resources = [namespace(), schema(image), *workloads(image, "review-project", "", "simulated"), *monitors()]
    deployments = [item for item in resources if item["kind"] == "Deployment"]
    assert {item["metadata"]["name"] for item in deployments} == {"web", *ROLES}
    for item in deployments:
        pod = item["spec"]["template"]["spec"]
        assert pod["imagePullSecrets"] == [{"name": "registry"}]
        assert pod["containers"][0]["envFrom"] == [{"secretRef": {"name": "database"}}]
    save_json(PRIVATE / "review-manifests.json", {"apiVersion": "v1", "kind": "List", "items": resources})
    for name, chart, repo, version, ns, values in (
        ("keda", "keda", "https://kedacore.github.io/charts", "2.21.1", "keda", []),
        ("metrics", "kube-prometheus-stack", "https://prometheus-community.github.io/helm-charts",
         "93.11.0", "monitoring", ["-f", str(DATA / "monitoring/values.yaml")]),
    ):
        rendered = run(["helm", "template", name, chart, "--repo", repo, "--version", version,
                        "--namespace", ns, "--kube-version", "1.37.2", "--include-crds", *values], capture=True)
        (PRIVATE / f"review-{name}.yaml").write_text(rendered)
    print("Local review passed: Python, shell syntax, Terraform, application contracts and Helm rendering.")
    print("Cloud deployment and runtime checks remain pending. No cloud resources were changed.")


def config(path):
    value = json.loads(path.read_text())
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", value["project_id"]):
        raise ValueError("Replace the project placeholder with the cloud team's project ID.")
    if not re.fullmatch(r"[a-z]+-[a-z]+[0-9]+", value["region"]):
        raise ValueError("Supply the cloud team's region.")
    if not re.fullmatch(r"projects/" + re.escape(value["project_id"]) + r"/global/networks/[a-z][a-z0-9-]+", value["network_id"]):
        raise ValueError("The network reference must belong to the selected project.")
    account = value["node_service_account_email"]
    if not re.fullmatch(r"[a-z][a-z0-9-]+@" + re.escape(value["project_id"]) + r"\.iam\.gserviceaccount\.com", account):
        raise ValueError("Supply the existing nodes' attached service account.")
    nodes = value["nodes"]
    if len(nodes) != 3 or any(len({node[key] for node in nodes}) != 3 for key in ("name", "zone", "ip")):
        raise ValueError("Supply three distinct nodes, private IPs and zones.")
    for node in nodes:
        if not re.fullmatch(r"[a-z][a-z0-9-]+", node["name"]):
            raise ValueError("Invalid VM name.")
        if not re.fullmatch(re.escape(value["region"]) + r"-[a-z]", node["zone"]):
            raise ValueError("Each zone must belong to the selected region.")
        address = ipaddress.ip_address(node["ip"])
        if address.version != 4 or not address.is_private or address.is_loopback:
            raise ValueError("Supply private IPv4 node addresses.")
        if any(address in ipaddress.ip_network(cidr) for cidr in ("10.42.0.0/16", "10.43.0.0/16")):
            raise ValueError("Node addresses overlap the default K3s pod/service ranges.")
    if value["model_mode"] not in ("simulated", "live"):
        raise ValueError("Model mode must be simulated or live.")
    if value["model_mode"] == "live" and not re.fullmatch(r"[a-zA-Z0-9._-]+", value["model_id"]):
        raise ValueError("Live mode needs an accessible model ID.")
    for key in ("repository_id", "database_instance_name"):
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,60}[a-z0-9]", value[key]):
            raise ValueError(f"Invalid {key}.")
    return value


class Delivery:
    def __init__(self, settings):
        self.settings = settings
        self.gc = ["gcloud", "--quiet", "--project", settings["project_id"]]
        PRIVATE.mkdir(parents=True, exist_ok=True)

    def ssh(self, index, command, *, capture=False, data=None):
        node = self.settings["nodes"][index]
        return run(self.gc + ["compute", "ssh", node["name"], "--zone", node["zone"],
                   "--tunnel-through-iap", "--command", command, "--", "-T"], capture=capture, data=data)

    def tf(self, person, *args, capture=False):
        folder = CLUSTER if person == 3 else DATA
        return run(["terraform", f"-chdir={folder / 'terraform'}", *args], capture=capture)

    def initialise(self):
        common = {key: self.settings[key] for key in ("project_id", "region")}
        variables = {
            3: {**common, "node_service_account_email": self.settings["node_service_account_email"],
                "repository_id": self.settings["repository_id"]},
            4: {**common, "network_id": self.settings["network_id"],
                "instance_name": self.settings["database_instance_name"]},
        }
        token = run(self.gc + ["auth", "print-access-token"], capture=True)
        # Terraform uses the same authorised operator as gcloud, without writing a key file.
        os.environ["GOOGLE_OAUTH_ACCESS_TOKEN"] = token
        for person, values in variables.items():
            save_json(PRIVATE / f"person{person}.tfvars.json", values)
            self.tf(person, "init", "-input=false", "-reconfigure",
                    f"-backend-config=path={PRIVATE / f'person{person}.tfstate'}")

    def plan(self):
        self.initialise()
        for person in (3, 4):
            self.tf(person, "plan", "-input=false", f"-var-file={PRIVATE / f'person{person}.tfvars.json'}",
                    f"-out={PRIVATE / f'person{person}.tfplan'}")

    def outputs(self, person):
        return {key: item["value"] for key, item in json.loads(self.tf(person, "output", "-json", capture=True)).items()}

    def apply_objects(self, objects):
        self.ssh(0, f"{K} apply -f -", data=json.dumps({"apiVersion": "v1", "kind": "List", "items": objects}).encode())

    def upload(self):
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
            for folder in (ROOT / "app", CLUSTER, DATA / "monitoring"):
                for path in sorted(folder.rglob("*")):
                    if path.is_file() and path.suffix in (".py", ".sh", ".yaml", ".txt", ".sql", ".html"):
                        if not any(part in ("__pycache__", ".terraform") for part in path.parts):
                            bundle.add(path, arcname=str(path.relative_to(ROOT)))
            for name in ("Dockerfile", ".dockerignore"):
                bundle.add(ROOT / "app" / name, arcname=f"app/{name}")
        for index in range(3):
            self.ssh(index, 'mkdir -p "$HOME/story-delivery" && tar xzf - -C "$HOME/story-delivery"', data=archive.getvalue())

    def registry_refresh(self, host):
        for index in range(3):
            # Resolve the SSH user's directory before switching to root.
            script = self.ssh(index, 'readlink -f "$HOME/story-delivery/cloud/person3-cluster/refresh_registry.py"', capture=True)
            service = "[Unit]\nDescription=Refresh story registry credentials\nAfter=k3s.service network-online.target\n" \
                + f"[Service]\nType=oneshot\nExecStart=/usr/bin/python3 {script} {host}\n"
            timer = "[Unit]\nDescription=Refresh story registry token every 20 minutes\n" \
                + "[Timer]\nOnBootSec=30\nOnUnitActiveSec=20min\nRandomizedDelaySec=60\n[Install]\nWantedBy=timers.target\n"
            self.ssh(index, "sudo tee /etc/systemd/system/story-registry.service >/dev/null", data=service.encode())
            self.ssh(index, "sudo tee /etc/systemd/system/story-registry.timer >/dev/null", data=timer.encode())
            self.ssh(index, "sudo systemctl daemon-reload && sudo systemctl enable --now story-registry.timer && sudo systemctl start story-registry.service")

    def deploy(self):
        apis = ("compute", "iam", "iap", "cloudresourcemanager", "artifactregistry", "sqladmin", "servicenetworking")
        if self.settings["model_mode"] == "live":
            apis += ("aiplatform",)
        run(self.gc + ["services", "enable", *[name + ".googleapis.com" for name in apis]])
        # VM inventory is supplied explicitly. Person 2's resources and state are never applied here.
        for node in self.settings["nodes"]:
            observed = json.loads(run(self.gc + ["compute", "instances", "describe", node["name"],
                                       "--zone", node["zone"], "--format=json"], capture=True))
            if observed["status"] != "RUNNING" or any(nic.get("accessConfigs") for nic in observed["networkInterfaces"]):
                raise RuntimeError("Expected running private VMs from Person 2.")
            nic = observed["networkInterfaces"][0]
            expected_network = self.settings["network_id"]
            if nic["networkIP"] != node["ip"] or not nic["network"].endswith("/" + expected_network):
                raise RuntimeError("VM address or network differs from the supplied handoff.")
            if self.settings["node_service_account_email"] not in [account["email"] for account in observed.get("serviceAccounts", [])]:
                raise RuntimeError("VM identity differs from the supplied handoff.")
        self.plan()
        for person in (3, 4):
            self.tf(person, "apply", "-input=false", str(PRIVATE / f"person{person}.tfplan"))
        registry = self.outputs(3)
        database = self.outputs(4)
        self.upload()
        token_file = PRIVATE / "join-token"
        if not token_file.exists():
            # Resume an existing cluster when this operator has lost only the local token file.
            token = self.ssh(0, "if sudo test -f /var/lib/rancher/k3s/server/token; then sudo cat /var/lib/rancher/k3s/server/token; fi", capture=True)
            token_file.write_text(token or secrets.token_hex(32))
            token_file.chmod(0o600)
        for index, node in enumerate(self.settings["nodes"]):
            join = "first" if index == 0 else self.settings["nodes"][0]["ip"]
            command = 'sudo bash "$HOME/story-delivery/cloud/person3-cluster/bootstrap.sh" ' + shlex.join([join, node["ip"], K3S_VERSION])
            self.ssh(index, command, data=(token_file.read_text() + "\n").encode())
        self.ssh(0, f"{K} wait nodes --all --for=condition=Ready --timeout=5m")
        self.apply_objects([namespace()])
        self.registry_refresh(registry["image_base"].split("/")[0])
        digest = hashlib.sha256()
        for path in sorted((ROOT / "app").iterdir()):
            if path.is_file():
                digest.update(path.name.encode() + path.read_bytes())
        image = registry["image_base"] + ":" + digest.hexdigest()[:16]
        self.ssh(0, 'sudo bash "$HOME/story-delivery/cloud/person3-cluster/image.sh" ' + shlex.quote(image) + ' "$HOME/story-delivery/app"')
        self.ssh(0, 'sudo bash "$HOME/story-delivery/cloud/person3-cluster/addons.sh" "$HOME/story-delivery"')
        encoded_url = base64.b64encode(database["database_url"].encode()).decode()
        secret = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "database", "namespace": "story"},
                  "data": {"DATABASE_URL": encoded_url, "KEDA_DATABASE_URL": encoded_url}}
        self.apply_objects([secret])
        migration = schema(image)
        previous = self.ssh(0, f"{K} -n story get job/{migration['metadata']['name']} --ignore-not-found -o json", capture=True)
        if previous and json.loads(previous).get("status", {}).get("failed"):
            self.ssh(0, f"{K} -n story delete job/{migration['metadata']['name']} --wait=true")
        self.apply_objects([migration])
        self.ssh(0, f"{K} -n story wait --for=condition=complete job/{migration['metadata']['name']} --timeout=5m")
        self.apply_objects(list(workloads(image, self.settings["project_id"], self.settings["model_id"], self.settings["model_mode"])))
        self.apply_objects(list(monitors()))
        dashboard = run([sys.executable, str(DATA / "monitoring/dashboard.py")], capture=True)
        self.ssh(0, f"{K} apply -f -", data=dashboard.encode())
        for name in ("web", *ROLES):
            self.ssh(0, f"{K} -n story rollout status deployment/{name} --timeout=5m")
        save_json(PRIVATE / "deployment.json", {"project_id": self.settings["project_id"], "image": image,
                  "model_mode": self.settings["model_mode"], "database_instance": database["instance_name"]})
        print("Workloads deployed. Run runtime acceptance checks before claiming the cloud is verified.")

    def open(self, grafana):
        namespace, service, local_port, remote_port = ("monitoring", "metrics-grafana", 3000, 80) if grafana else ("story", "web", 8080, 8080)
        address = self.ssh(0, f"{K} -n {namespace} get service {service} -o jsonpath='{{.spec.clusterIP}}'", capture=True)
        node = self.settings["nodes"][0]
        print(f"Open http://127.0.0.1:{local_port}", flush=True)
        run(self.gc + ["compute", "ssh", node["name"], "--zone", node["zone"], "--tunnel-through-iap",
                       "--", "-N", "-o", "ExitOnForwardFailure=yes", "-L", f"127.0.0.1:{local_port}:{address}:{remote_port}"])

    def status(self):
        self.ssh(0, f"set -e\n{K} get nodes -o wide\n{K} -n story get pods,deployments,scaledobjects,hpa -o wide")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("review", "plan", "deploy", "open", "grafana", "status"), default="review", nargs="?")
    parser.add_argument("--config", type=Path, default=CLOUD / "config.json")
    args = parser.parse_args()
    if args.action == "review":
        review()
        return
    delivery = Delivery(config(args.config))
    if args.action in ("plan", "deploy"):
        import fcntl
        with (PRIVATE / "operation.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("Another plan or deployment is running in this checkout.") from error
            if args.action == "plan":
                delivery.plan()
            else:
                delivery.deploy()
        return
    if args.action in ("open", "grafana"):
        delivery.open(args.action == "grafana")
    else:
        delivery.status()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
