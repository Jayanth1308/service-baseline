variable "kubeconfig" {
  description = "Path to a kubeconfig. Required only for apply, not for validate."
  type        = string
  default     = "~/.kube/config"
}

variable "namespace" {
  description = "Namespace for the service."
  type        = string
  default     = "service-baseline"
}

variable "service_name" {
  description = "Service name; also the service account, the Vault role and the Vault policy."
  type        = string
  default     = "service-baseline"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,40}$", var.service_name))
    error_message = "Use a lowercase DNS label."
  }
}

variable "vault_address" {
  description = "Vault address. The token comes from VAULT_TOKEN or the Vault CLI login."
  type        = string
  default     = "https://vault.example.internal:8200"
}

variable "vault_kubernetes_auth_path" {
  description = "Mount path of the Kubernetes auth method in Vault."
  type        = string
  default     = "kubernetes"
}

variable "vault_audience" {
  description = "Audience Vault expects in the service account token."
  type        = string
  default     = "vault"
}
