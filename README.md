# Service baseline

The shape every service gets before it goes to production: its own Deployment and identity, secrets from Vault as a file, the restricted Pod Security profile, a default-deny network, a disruption budget, autoscaling, and alerts that point at the fix. The rules are written as tests, so a pull request can't quietly undo them.

> **About this repo.** This is a public example of the hardening approach I use at work: IAM and SSO in one place, secrets in HashiCorp Vault, and shared multi-container pods split into one service per deployment. It is not that infrastructure, which stays private. The service is a stand-in, and the Vault address and secret values are placeholders.

## What changes compared with a typical first deployment

| Before | Here | Where |
|---|---|---|
| Secrets in env vars or a Kubernetes Secret anyone in the namespace can read | Vault Agent renders `kv/service-baseline/config` to a file; the app re-reads it on rotation and logs a fingerprint, never the value | `deploy/kubernetes/base/deployment.yaml`, `app/server.py` |
| Several services in one pod, one service account for all | One application container per pod; one service account; one Vault policy and role bound to that account and namespace | `terraform/`, `vault/`, [docs/splitting-shared-pods.md](docs/splitting-shared-pods.md) |
| Runs as root, writable filesystem | Restricted Pod Security enforced on the namespace; non-root UID, read-only root, no privilege escalation, all capabilities dropped, RuntimeDefault seccomp | `namespace.yaml`, `deployment.yaml` |
| Any pod can call it, and it can call anything | Default deny. Ingress only from the ingress controller and Prometheus. Egress only to DNS, Vault, and HTTPS outside private ranges, with the cloud metadata server blocked | `networkpolicy.yaml` |
| A node drain takes it down | PDB with `minAvailable: 1`, HPA with at least 2 replicas, spread across zones and nodes, `maxUnavailable: 0` rollouts, a preStop delay and graceful SIGTERM | `pdb.yaml`, `hpa.yaml`, `deployment.yaml` |
| "Up" is the only signal | Readiness checks the secret is loaded; alerts for a missing config and a rejected rotation, each with a runbook | `deploy/prometheus/alerts.yml` |

## How the secret gets to the app

```
Vault (kv/service-baseline/config)
   ▲   Kubernetes auth: role "service-baseline" ← SA service-baseline in ns service-baseline
   │   policy: read kv/data/service-baseline/* only
vault-agent-init ── renders before the app starts ──▶ /vault/secrets/config.json (in-memory volume)
vault-agent      ── re-renders when it changes   ──▶        │
                                                    app re-reads on change; /ready = 503 until valid
```

- Nothing secret is in the manifests, the image, or the environment. `tests/test_manifests.py` fails on a Kubernetes `Secret` object, a `secretKeyRef`, or an env var whose name looks like a secret.
- A rotation that produces a broken file does not take the service down. Pods keep the last good values, and `SecretRotationRejected` opens a ticket. A pod that starts with no valid file stays unready, and `ConfigNotLoaded` pages.
- The Vault Agent containers are added by the injector at admission, so the static manifests show one container. The injector's default security context passes the restricted profile.

## Run it locally

```bash
docker compose -f deploy/compose/docker-compose.yml up --build
```

Locally, a fake `deploy/compose/dev-secrets/config.json` is mounted at the path Vault Agent would use. The container runs read-only, with no capabilities and `no-new-privileges`.

- Service: http://127.0.0.1:8080/ready
- Prometheus: http://127.0.0.1:9090
- Grafana: http://127.0.0.1:3000 (anonymous viewer), *Service baseline* dashboard
- Alertmanager: http://127.0.0.1:9093

Try it: edit the token in the dev file and `/` reports a new fingerprint without a restart. Delete the `upstream_token` key and `/ready` says it is serving the last good config.

## Deploy to a cluster

Prerequisites: Vault with a KV v2 mount at `kv`, the Kubernetes auth method enabled at `kubernetes`, and the Vault Agent Injector installed.

```bash
terraform -chdir=terraform init
terraform -chdir=terraform apply        # namespace, service account, Vault policy and role
vault kv put kv/service-baseline/config upstream_url=https://... upstream_token=...
kubectl apply -k deploy/kubernetes/overlays/prod
```

Terraform owns the identity pieces and kustomize owns the workload, so no object has two sources of truth.

## Checks

```bash
python -m unittest discover -s tests                       # policy tests on the rendered manifests
(cd app && python -m unittest test_server.py)              # readiness, rotation, metrics
kubectl kustomize deploy/kubernetes/overlays/prod | kubeconform -strict -summary
terraform -chdir=terraform fmt -check && terraform -chdir=terraform validate
```

CI also runs a Trivy misconfiguration scan on the manifests, a Trivy scan on the image, hadolint, `promtool check rules`, and the Ansible syntax check.

## When it pages

**ServiceDown**: Prometheus hasn't scraped a healthy target for 2 minutes. Check the pods (`kubectl -n service-baseline get pods`), then events, then the scrape target.

<a id="configbroken"></a>**ConfigNotLoaded / SecretRotationRejected**: the secret file is missing or invalid.

1. Check `kubectl logs <pod> -c vault-agent-init`, or `-c vault-agent` for a rotation. A `permission denied` error means the role or policy is wrong, and `no such file` means the path is wrong.
2. Run `vault kv get kv/service-baseline/config` and confirm both `upstream_url` and `upstream_token` are set.
3. Fix the secret in Vault, not in the cluster. Vault Agent re-renders within a minute, and the app picks it up.

**HighErrorRatio**: more than 5% of requests have been 5xx for 10 minutes. Read the service logs (JSON, one line per event) before changing the alert.
