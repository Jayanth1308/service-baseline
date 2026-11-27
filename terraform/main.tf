resource "kubernetes_namespace" "this" {
  metadata {
    name = var.namespace
  }
}

resource "kubernetes_deployment" "app" {
  metadata {
    name      = "service-baseline"
    namespace = kubernetes_namespace.this.metadata[0].name
    labels = {
      app = "service-baseline"
    }
  }

  spec {
    replicas = var.replicas

    selector {
      match_labels = {
        app = "service-baseline"
      }
    }

    template {
      metadata {
        labels = {
          app = "service-baseline"
        }
      }

      spec {
        container {
          name  = "app"
          image = var.image

          port {
            name           = "http"
            container_port = 8080
          }

          readiness_probe {
            http_get {
              path = "/health"
              port = "http"
            }
            period_seconds = 10
          }

          liveness_probe {
            http_get {
              path = "/health"
              port = "http"
            }
            period_seconds = 20
          }

          resources {
            requests = {
              cpu    = "50m"
              memory = "64Mi"
            }
            limits = {
              cpu    = "200m"
              memory = "128Mi"
            }
          }
        }
      }
    }
  }
}

resource "kubernetes_service" "app" {
  metadata {
    name      = "service-baseline"
    namespace = kubernetes_namespace.this.metadata[0].name
    labels = {
      app = "service-baseline"
    }
  }

  spec {
    selector = {
      app = "service-baseline"
    }

    port {
      name        = "http"
      port        = 8080
      target_port = "http"
    }
  }
}
