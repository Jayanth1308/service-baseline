"""Policy checks on the Kubernetes manifests, as plain tests.

These are the rules from the hardening work, written down so a pull request
cannot quietly undo them. They read the rendered overlay when `kubectl` is
installed (CI), and the base files otherwise.

Run: python -m unittest discover -s tests
"""

from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "deploy" / "kubernetes" / "base"
OVERLAY = ROOT / "deploy" / "kubernetes" / "overlays" / "prod"
SECRETISH = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|PRIVATE", re.IGNORECASE)
VAULT_SIDECAR_PREFIX = "vault.hashicorp.com/"


def load_docs() -> list[dict]:
    if shutil.which("kubectl"):
        text = subprocess.run(["kubectl", "kustomize", str(OVERLAY)], check=True, capture_output=True, text=True).stdout
    else:
        kustomization = yaml.safe_load((BASE / "kustomization.yaml").read_text())
        text = "\n---\n".join((BASE / name).read_text() for name in kustomization["resources"])
    return [doc for doc in yaml.safe_load_all(text) if doc]


DOCS = load_docs()


def of_kind(kind: str) -> list[dict]:
    return [d for d in DOCS if d["kind"] == kind]


def selects(selector: dict, labels: dict) -> bool:
    return all(labels.get(k) == v for k, v in (selector.get("matchLabels") or {}).items())


class Workloads(unittest.TestCase):
    def setUp(self):
        self.deployments = of_kind("Deployment")
        self.assertTrue(self.deployments)

    def test_one_application_container_per_pod(self):
        for d in self.deployments:
            containers = d["spec"]["template"]["spec"]["containers"]
            self.assertEqual(len(containers), 1, f"{d['metadata']['name']}: split extra containers into their own Deployment")

    def test_pod_security(self):
        for d in self.deployments:
            pod = d["spec"]["template"]["spec"]
            self.assertTrue(pod["securityContext"]["runAsNonRoot"])
            self.assertGreater(pod["securityContext"]["runAsUser"], 0)
            self.assertEqual(pod["securityContext"]["seccompProfile"]["type"], "RuntimeDefault")
            self.assertFalse(pod.get("hostNetwork") or pod.get("hostPID") or pod.get("hostIPC"))
            for c in pod["containers"]:
                sc = c["securityContext"]
                self.assertFalse(sc["allowPrivilegeEscalation"], c["name"])
                self.assertTrue(sc["readOnlyRootFilesystem"], c["name"])
                self.assertEqual(sc["capabilities"]["drop"], ["ALL"], c["name"])
                self.assertFalse(sc.get("privileged", False), c["name"])

    def test_resources_and_probes(self):
        for d in self.deployments:
            for c in d["spec"]["template"]["spec"]["containers"]:
                self.assertIn("memory", c["resources"]["limits"], c["name"])
                self.assertIn("cpu", c["resources"]["requests"], c["name"])
                self.assertIn("readinessProbe", c)
                self.assertIn("livenessProbe", c)
                self.assertNotEqual(c["readinessProbe"], c["livenessProbe"], "readiness must check dependencies; liveness must not")

    def test_no_secrets_in_the_spec(self):
        self.assertEqual(of_kind("Secret"), [], "secrets come from Vault, not from manifests")
        for d in self.deployments:
            for c in d["spec"]["template"]["spec"]["containers"]:
                for env in c.get("env", []):
                    self.assertFalse(SECRETISH.search(env["name"]), f"{env['name']} looks like a secret in an env var")
                    self.assertNotIn("secretKeyRef", env.get("valueFrom", {}), env["name"])
                self.assertFalse(any("secretRef" in src for src in c.get("envFrom", [])))

    def test_image_is_pinned(self):
        for d in self.deployments:
            for c in d["spec"]["template"]["spec"]["containers"]:
                image = c["image"]
                self.assertTrue("@sha256:" in image or (":" in image.rsplit("/", 1)[-1] and not image.endswith(":latest")), image)

    def test_vault_agent_uses_the_service_account_as_role(self):
        for d in self.deployments:
            pod = d["spec"]["template"]
            annotations = pod["metadata"]["annotations"]
            self.assertEqual(annotations[VAULT_SIDECAR_PREFIX + "agent-inject"], "true")
            self.assertEqual(annotations[VAULT_SIDECAR_PREFIX + "role"], pod["spec"]["serviceAccountName"])
            path = annotations[VAULT_SIDECAR_PREFIX + "agent-inject-secret-config.json"]
            self.assertTrue(path.startswith(f"kv/data/{d['metadata']['name']}/"), "a service reads only its own secret path")


class Surroundings(unittest.TestCase):
    def test_namespace_enforces_restricted(self):
        (ns,) = of_kind("Namespace")
        self.assertEqual(ns["metadata"]["labels"]["pod-security.kubernetes.io/enforce"], "restricted")

    def test_every_deployment_has_a_pdb_and_an_hpa(self):
        for d in of_kind("Deployment"):
            labels = d["spec"]["template"]["metadata"]["labels"]
            self.assertTrue(any(selects(p["spec"]["selector"], labels) for p in of_kind("PodDisruptionBudget")), d["metadata"]["name"])
            hpas = [h for h in of_kind("HorizontalPodAutoscaler") if h["spec"]["scaleTargetRef"]["name"] == d["metadata"]["name"]]
            self.assertEqual(len(hpas), 1)
            self.assertGreaterEqual(hpas[0]["spec"]["minReplicas"], 2, "one replica cannot survive a drain")
            self.assertNotIn("replicas", d["spec"], "the HPA owns the replica count")

    def test_default_deny_and_no_metadata_server(self):
        policies = of_kind("NetworkPolicy")
        deny = [p for p in policies if p["spec"]["podSelector"] == {} and set(p["spec"]["policyTypes"]) == {"Ingress", "Egress"}]
        self.assertEqual(len(deny), 1)
        self.assertNotIn("ingress", deny[0]["spec"])
        self.assertNotIn("egress", deny[0]["spec"])
        for p in policies:
            for rule in p["spec"].get("egress", []):
                for peer in rule.get("to", []):
                    block = peer.get("ipBlock")
                    if block and block["cidr"] == "0.0.0.0/0":
                        self.assertIn("169.254.169.254/32", block.get("except", []))

    def test_service_account_has_no_rbac(self):
        self.assertEqual(of_kind("RoleBinding") + of_kind("ClusterRoleBinding"), [])


if __name__ == "__main__":
    unittest.main()
