import json
panels = []
for idx,(title,query,unit) in enumerate([
    ("Agent replicas", 'kube_deployment_status_replicas_available{namespace="story",deployment!="web"}', "short"),
    ("Agent CPU", 'sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="story",container!=""}[2m]))', "cores"),
    ("Inference calls per minute", 'sum by (role) (rate(story_worker_tasks_total[2m])) * 60', "short"),
    ("Inference latency p95", 'histogram_quantile(0.95, sum by (le) (rate(story_inference_seconds_bucket[2m])))', "s"),
]):
    panels.append({"type":"timeseries","id":idx+1,"title":title,"gridPos":{"x":12*(idx%2),"y":8*(idx//2),"w":12,"h":8},
                   "targets":[{"expr":query,"refId":"A"}],"fieldConfig":{"defaults":{"unit":unit}}})
dashboard = {"title":"Story agents","uid":"story-agents","schemaVersion":39,"refresh":"10s","panels":panels}
print(json.dumps({"apiVersion":"v1","kind":"ConfigMap","metadata":{"name":"story-dashboard","namespace":"monitoring",
                  "labels":{"grafana_dashboard":"1"}},"data":{"story.json":json.dumps(dashboard)}}))
