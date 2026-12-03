# Platform pieces for one service. The workload itself (Deployment, Service, PDB,
# HPA, NetworkPolicy) lives in deploy/kubernetes and is applied with kustomize,
# so there is one source of truth for each object.

resource "kubernetes_namespace" "this" {
  metadata {
    name = var.namespace
    labels = {
      "pod-security.kubernetes.io/enforce"         = "restricted"
      "pod-security.kubernetes.io/enforce-version" = "latest"
      "pod-security.kubernetes.io/warn"            = "restricted"
      "pod-security.kubernetes.io/audit"           = "restricted"
    }
  }
}

# The service's identity. No RBAC bindings: the token is only presented to Vault.
resource "kubernetes_service_account" "app" {
  metadata {
    name      = var.service_name
    namespace = kubernetes_namespace.this.metadata[0].name
  }
}
