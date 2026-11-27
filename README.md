# Service baseline

One service with a health check, Prometheus metrics, two alerts, a Grafana dashboard, a Kubernetes deployment, and Terraform for the same shape. CI checks the service, the Terraform, and the playbook.

## What a reviewer can see

| Piece | Where |
| --- | --- |
| Service | `app/server.py` — `/health` and `/metrics`, standard library only |
| Alerts | `deploy/prometheus/alerts.yml` — down for 2 minutes pages, error ratio above 5% for 10 minutes opens a ticket |
| Dashboard | `deploy/grafana/dashboards/service.json` |
| Kubernetes | `deploy/kubernetes/deployment.yaml` — 2 replicas, probes, requests and limits |
| Terraform | `terraform/` — same deployment, `terraform validate` in CI |
| Ansible | `ansible/deploy.yml` — starts the local stack |
| CI | `.github/workflows/ci.yml` |

## Run it

```bash
docker compose -f deploy/compose/docker-compose.yml up --build
```

- Service: http://127.0.0.1:8080/health
- Prometheus: http://127.0.0.1:9090
- Grafana: http://127.0.0.1:3000 (anonymous viewer). Open the **Service baseline** dashboard.
- Alertmanager: http://127.0.0.1:9093

Alertmanager uses the receiver named `local`.

```bash
docker compose -f deploy/compose/docker-compose.yml down
```

## Checks

```bash
python -m unittest discover -s app
terraform -chdir=terraform fmt -check
terraform -chdir=terraform init -backend=false
terraform -chdir=terraform validate
ansible-playbook --syntax-check ansible/deploy.yml
```

`terraform apply` needs a Kubernetes cluster and a kubeconfig. CI stops at validate.

## When it pages

**ServiceDown** means Prometheus has not scraped a healthy target for 2 minutes. Look at the process, then the scrape target.

**HighErrorRatio** means more than 5% of requests have been 5xx for 10 minutes. Look at the service logs before changing the alert.
