# Vault side of the service: one policy, one Kubernetes auth role.
# Assumes the shared KV v2 mount ("kv") and the Kubernetes auth method already
# exist; they are platform-wide, not per service.

resource "vault_policy" "app" {
  name   = var.service_name
  policy = file("${path.module}/../vault/${var.service_name}.hcl")
}

resource "vault_kubernetes_auth_backend_role" "app" {
  backend                          = var.vault_kubernetes_auth_path
  role_name                        = var.service_name
  bound_service_account_names      = [kubernetes_service_account.app.metadata[0].name]
  bound_service_account_namespaces = [kubernetes_namespace.this.metadata[0].name]
  token_policies                   = [vault_policy.app.name]
  token_ttl                        = 3600
  token_max_ttl                    = 14400
  audience                         = var.vault_audience
}
