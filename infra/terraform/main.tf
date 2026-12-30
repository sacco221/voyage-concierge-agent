locals {
  service_name = "voyage-concierge-${var.environment}"
  required_apis = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudtrace.googleapis.com",
    "dlp.googleapis.com",
    "logging.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "sqladmin.googleapis.com",
  ])
  # Least-privilege IAM roles for the agent runtime service account.
  runtime_sa_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/dlp.user",
    "roles/cloudsql.client",
  ])
}

resource "google_project_service" "enabled_apis" {
  for_each           = local.required_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# Dedicated least-privilege Service Account (never uses default Compute SA)
resource "google_service_account" "agent_runtime" {
  account_id   = "voyage-concierge-sa"
  display_name = "Voyage Concierge Agent Runtime (${var.environment})"
  description  = "Least-privilege identity for the Voyage Concierge ADK multi-agent runtime."
  depends_on   = [google_project_service.enabled_apis]
}

resource "google_project_iam_member" "agent_runtime_roles" {
  for_each = local.runtime_sa_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# Artifact Registry repository for container images
resource "google_artifact_registry_repository" "agent_images" {
  location      = var.region
  repository_id = "voyage-concierge"
  description   = "Container images for Voyage Concierge Agent"
  format        = "DOCKER"
  depends_on    = [google_project_service.enabled_apis]
}

# Secret Manager containers only (secret values are populated out-of-band, never in HCL)
resource "google_secret_manager_secret" "gemini_api_key" {
  secret_id = "voyage-concierge-gemini-api-key"
  replication {
    auto {}
  }
  depends_on = [google_project_service.enabled_apis]
}

resource "google_secret_manager_secret" "session_db_url" {
  secret_id = "voyage-concierge-session-db-url"
  replication {
    auto {}
  }
  depends_on = [google_project_service.enabled_apis]
}

# Scoped per-secret IAM access (only these two secrets, not project-wide)
resource "google_secret_manager_secret_iam_member" "gemini_key_accessor" {
  secret_id = google_secret_manager_secret.gemini_api_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_secret_manager_secret_iam_member" "session_db_accessor" {
  secret_id = google_secret_manager_secret.session_db_url.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# Optional persistent PostgreSQL database for ADK DatabaseSessionService
resource "google_sql_database_instance" "sessions" {
  count               = var.enable_cloud_sql ? 1 : 0
  name                = "${local.service_name}-sessions"
  region              = var.region
  database_version    = "POSTGRES_16"
  deletion_protection = var.environment == "production"

  settings {
    tier = "db-f1-micro"
    ip_configuration {
      ipv4_enabled = false
      ssl_mode     = "ENCRYPTED_ONLY"
    }
    backup_configuration {
      enabled = true
    }
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_sql_database" "adk_sessions_db" {
  count    = var.enable_cloud_sql ? 1 : 0
  name     = "voyage_adk_sessions"
  instance = google_sql_database_instance.sessions[0].name
}

# Managed Cloud Run v2 service with secret injection and OTel tracing enabled
resource "google_cloud_run_v2_service" "agent_service" {
  name     = local.service_name
  location = var.region
  ingress  = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"

  template {
    service_account = google_service_account.agent_runtime.email
    scaling {
      min_instance_count = 0
      max_instance_count = 5
    }

    containers {
      image = var.container_image

      env {
        name  = "APP_ENV"
        value = var.environment
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }
      env {
        name  = "GCP_LOCATION"
        value = var.region
      }
      env {
        name  = "USE_VERTEX_AI"
        value = "true"
      }
      env {
        name  = "OTEL_EXPORTER_MODE"
        value = "gcp"
      }
      env {
        name  = "ENABLE_CLOUD_DLP"
        value = "true"
      }
      env {
        name  = "HITL_BOOKING_THRESHOLD_USD"
        value = tostring(var.hitl_booking_threshold_usd)
      }
      env {
        name = "GOOGLE_API_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.gemini_api_key.secret_id
            version = "latest"
          }
        }
      }
      env {
        name = "SESSION_DB_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.session_db_url.secret_id
            version = "latest"
          }
        }
      }
    }
  }

  depends_on = [
    google_secret_manager_secret_iam_member.gemini_key_accessor,
    google_secret_manager_secret_iam_member.session_db_accessor,
  ]
}
