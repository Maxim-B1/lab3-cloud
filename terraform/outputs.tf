output "ingest_url" {
  description = "Public HTTP endpoint for telemetry ingestion"
  value       = "https://${azurerm_function_app_flex_consumption.func.default_hostname}/api/ingest"
}

output "history_url_template" {
  description = "Endpoint template for querying sensor history"
  value       = "https://${azurerm_function_app_flex_consumption.func.default_hostname}/api/sensors/{sensor_id}/history"
}

output "function_app_name" {
  description = "Deployed Azure Function App name"
  value       = azurerm_function_app_flex_consumption.func.name
}

output "servicebus_namespace" {
  description = "Deployed Service Bus namespace name"
  value       = azurerm_servicebus_namespace.sb.name
}

output "storage_account_name" {
  description = "Storage account hosting the measurements table"
  value       = azurerm_storage_account.func_sa.name
}
