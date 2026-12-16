variable "location" {
  description = "Azure region for deploying resources"
  type        = string
  default     = "germanywestcentral"
}

variable "project_prefix" {
  description = "Prefix used for naming Azure resources"
  type        = string
  default     = "iotlab3"
}

variable "ingest_api_key" {
  description = "API key expected in the x-api-key request header"
  type        = string
  sensitive   = true
}
