output "agent_service_account_email" {
  description = "Least-privilege service account email assigned to the agent runtime."
  value       = google_service_account.agent_runtime.email
}

output "cloud_run_service_uri" {
  description = "Deployed Cloud Run service URI for Voyage Concierge."
  value       = google_cloud_run_v2_service.agent_service.uri
}

output "gemini_api_key_secret_name" {
  description = "Secret Manager resource ID for the Gemini API key."
  value       = google_secret_manager_secret.gemini_api_key.id
}

output "session_db_url_secret_name" {
  description = "Secret Manager resource ID for the persistent session DB URL."
  value       = google_secret_manager_secret.session_db_url.id
}
