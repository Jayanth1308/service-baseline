# Read-only access to this service's own secrets, and nothing else.
# Applied by terraform/vault.tf; bound to the service-baseline service account
# in the service-baseline namespace through the Kubernetes auth method.

path "kv/data/service-baseline/*" {
  capabilities = ["read"]
}

# Let Vault Agent see secret versions (used for re-rendering), without listing other services.
path "kv/metadata/service-baseline/*" {
  capabilities = ["read"]
}
