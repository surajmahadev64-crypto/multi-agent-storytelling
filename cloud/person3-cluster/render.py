"""Render application objects without contacting Kubernetes or GCP."""
import argparse
import hashlib
import json

ROLES = ("plot", "character", "dialogue", "critic")
SECURITY = {"runAsNonRoot": True, "runAsUser": 65532,
            "allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]},
            "seccompProfile": {"type": "RuntimeDefault"}}


def namespace():
    return {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "story"}}


def obj(kind, name, spec, api="v1"):
    return {"apiVersion": api, "kind": kind, "metadata": {"name": name, "namespace": "story"},
            "spec": spec}


def schema(image):
    name = "story-schema-" + hashlib.sha256(image.encode()).hexdigest()[:12]
    return obj("Job", name, {"backoffLimit": 3, "activeDeadlineSeconds": 300,
        "ttlSecondsAfterFinished": 600, "template": {"spec": {
            "restartPolicy": "OnFailure", "automountServiceAccountToken": False,
            "imagePullSecrets": [{"name": "registry"}],
            "containers": [{"name": "schema", "image": image, "imagePullPolicy": "IfNotPresent",
                "securityContext": SECURITY, "envFrom": [{"secretRef": {"name": "database"}}],
                "command": ["python", "-c", "import story; story.initialize()"],
                "resources": {"requests": {"cpu": "50m", "memory": "100Mi"},
                              "limits": {"cpu": "500m", "memory": "256Mi"}}}]}}}, "batch/v1")


def workloads(image, project, model, mode):
    for name in ("web", *ROLES):
        web = name == "web"
        port = 8080 if web else 9101
        labels = {"app": name, "group": "web" if web else "worker"}
        environment = {"PROJECT": project, "MODEL": model, "MODEL_MODE": mode}
        if not web:
            environment["ROLE"] = name
        container = {"name": name, "image": image, "imagePullPolicy": "IfNotPresent",
            "securityContext": SECURITY, "envFrom": [{"secretRef": {"name": "database"}}],
            "env": [{"name": key, "value": value} for key, value in environment.items()],
            "ports": [{"name": "http", "containerPort": port}],
            "resources": {"requests": {"cpu": "75m", "memory": "140Mi"},
                          "limits": {"cpu": "750m", "memory": "384Mi"}},
            "readinessProbe": {"httpGet": {"path": "/ready" if web else "/metrics", "port": "http"},
                               "periodSeconds": 8},
            "livenessProbe": {"httpGet": {"path": "/" if web else "/metrics", "port": "http"},
                              "initialDelaySeconds": 20, "periodSeconds": 15}}
        if not web:
            container["command"] = ["python", "agent.py"]
        pod = {"automountServiceAccountToken": False, "imagePullSecrets": [{"name": "registry"}],
            "containers": [container],
            "tolerations": [{"key": key, "operator": "Exists", "effect": "NoExecute",
                             "tolerationSeconds": 30}
                            for key in ("node.kubernetes.io/not-ready", "node.kubernetes.io/unreachable")],
            "topologySpreadConstraints": [{"maxSkew": 1, "topologyKey": "kubernetes.io/hostname",
                "whenUnsatisfiable": "ScheduleAnyway", "labelSelector": {"matchLabels": {"group": labels["group"]}}}]}
        deployment = obj("Deployment", name, {
            "selector": {"matchLabels": {"app": name}},
            "template": {"metadata": {"labels": labels}, "spec": pod}}, "apps/v1")
        # KEDA owns worker replica counts after creation. Web replicas remain explicit.
        if web:
            deployment["spec"]["replicas"] = 2
        yield deployment
        service = obj("Service", name, {"type": "ClusterIP", "selector": {"app": name},
            "ports": [{"name": "http", "port": port, "targetPort": "http"}]})
        service["metadata"]["labels"] = {"monitor": "story-web" if web else "story-worker"}
        yield service
        if not web:
            yield obj("ScaledObject", name, {"scaleTargetRef": {"name": name},
                "minReplicaCount": 1, "maxReplicaCount": 2, "pollingInterval": 5,
                "triggers": [{"type": "postgresql", "metadata": {
                    "connectionFromEnv": "KEDA_DATABASE_URL", "targetQueryValue": "1",
                    "query": "SELECT count(*) FROM jobs j JOIN turns t ON j.turn_id=t.id "
                             f"WHERE j.role='{name}' AND j.result IS NULL AND t.status='pending' "
                             "AND (j.expires IS NULL OR j.expires < now())"}}]}, "keda.sh/v1alpha1")
    yield obj("PodDisruptionBudget", "web", {"minAvailable": 1,
        "selector": {"matchLabels": {"app": "web"}}}, "policy/v1")


def monitors():
    for name, path in (("story-web", "/metrics/"), ("story-worker", "/metrics")):
        monitor = obj("ServiceMonitor", name, {"selector": {"matchLabels": {"monitor": name}},
            "endpoints": [{"port": "http", "interval": "10s", "path": path}]}, "monitoring.coreos.com/v1")
        monitor["metadata"]["labels"] = {"release": "metrics"}
        yield monitor


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--model", default="")
    parser.add_argument("--mode", choices=("simulated", "live"), default="simulated")
    args = parser.parse_args()
    objects = [namespace(), schema(args.image), *workloads(args.image, args.project, args.model, args.mode), *monitors()]
    print(json.dumps({"apiVersion": "v1", "kind": "List", "items": objects}, indent=2))
