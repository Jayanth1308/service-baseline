output "namespace" {
  value = kubernetes_namespace.this.metadata[0].name
}

output "service_account" {
  value = kubernetes_service_account.app.metadata[0].name
}

output "vault_role" {
  value = vault_kubernetes_auth_backend_role.app.role_name
}
