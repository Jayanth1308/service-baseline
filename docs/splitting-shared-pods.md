# Splitting a shared pod into one service per Deployment

This is a playbook, not a record of one migration. It describes how to take a pod that runs several unrelated containers (for example an API, a worker and a cron loop that were packed together to save effort) and end with the shape in `deploy/kubernetes/base`.

## Why split

- **Blast radius.** In a shared pod, one container's OOM kill or crash loop restarts its neighbours' pod, and a bad deploy of one ships all of them.
- **Identity.** Every container in a pod shares the service account, so every one can read every secret any of them needs. Splitting is what makes a per-service Vault role mean something.
- **Scaling and limits.** An HPA scales the whole pod, so the busy container drags idle ones along with it. Requests and limits describe the pod's worst case, not any one service.
- **Ownership.** Alerts, dashboards and on-call map cleanly to a Deployment, and poorly to "container 3 of the shared pod".

Sidecars that exist *for* the main container stay with it: Vault Agent, a log shipper, a proxy. The rule is one application container per pod, not one container.

## Steps, per container being moved out

1. **Inventory what it shares.** List the volumes, environment variables, secrets, ports and `localhost` calls it uses. Calls to `localhost` across containers become calls to a Service. A shared `emptyDir` becomes either an API, a queue, or a reason to keep the two together.
2. **Give it an identity.** Create a ServiceAccount, a Vault policy covering only its own paths (`kv/data/<service>/*`), and a Kubernetes auth role bound to that account and namespace (`terraform/vault.tf`).
3. **Move its secrets.** Copy each value it needs from the old shared secret into `kv/<service>/...`. Have Vault Agent render them to a file, and read the file (`app/server.py`). Delete the env vars from the spec; `tests/test_manifests.py` fails if a secret-looking env var comes back.
4. **Write its Deployment** from the base: probes (readiness checks its own dependencies, liveness does not), requests and memory limits sized from its own usage, the restricted security context, a PDB, an HPA, and NetworkPolicies allowing only the callers and destinations it actually has.
5. **Run both for a while.** Deploy the new Deployment next to the old pod with the container still in it, but send traffic and scheduled work to only one of them. Watch the new service's error ratio and latency on its own dashboard.
6. **Remove the container from the shared pod,** then remove the old shared secret's keys that nothing reads any more. Rotate any secret that the shared pod could read, because every container in it could have read it.

## Checks before calling it done

- `kubectl auth can-i --list --as=system:serviceaccount:<ns>:<sa>` shows nothing beyond the defaults.
- `vault token capabilities` for the role on another service's path returns `deny`.
- A pod of the new service with its secret path removed fails readiness, and the `ConfigNotLoaded` alert fires.
- Draining a node never takes the service below its PDB.
