variable "project_id" {
  description = "Target Google Cloud project ID for deploying Voyage Concierge Agent."
  type        = string
}

variable "region" {
  description = "Google Cloud region for Cloud Run, Cloud SQL, and Vertex AI resources."
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Deployment environment label (dev, staging, or production)."
  type        = string
  default     = "staging"

  validation {
    condition     = contains(["dev", "staging", "production"], var.environment)
    error_message = "environment must be one of: dev, staging, production."
  }
}

variable "container_image" {
  description = "Container image URI in Artifact Registry for the Cloud Run agent service."
  type        = string
  default     = "us-central1-docker.pkg.dev/PROJECT_ID/voyage-concierge/agent:latest"
}

variable "enable_cloud_sql" {
  description = "Provision a managed Cloud SQL PostgreSQL instance for persistent ADK sessions."
  type        = bool
  default     = true
}

variable "hitl_booking_threshold_usd" {
  description = "USD threshold above which confirm_high_value_travel_booking enforces HITL approval."
  type        = number
  default     = 500
}
