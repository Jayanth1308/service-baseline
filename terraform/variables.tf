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

variable "image" {
  description = "Container image to run."
  type        = string
  default     = "service-baseline:local"
}

variable "replicas" {
  description = "Number of pods."
  type        = number
  default     = 2
}
