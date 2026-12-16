terraform {
  required_version = ">= 1.5.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.5"
    }
  }
}

provider "azurerm" {
  features {}
}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "azurerm_resource_group" "rg" {
  name     = "${var.project_prefix}-rg"
  location = var.location
}

# Service Bus namespace and telemetry queue
resource "azurerm_servicebus_namespace" "sb" {
  name                = "${var.project_prefix}-sb-${random_string.suffix.result}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  sku                 = "Basic"
}

resource "azurerm_servicebus_queue" "telemetry" {
  name          = "telemetry-queue"
  namespace_id  = azurerm_servicebus_namespace.sb.id
  lock_duration = "PT1M"
}

# Storage account for deployment packages and telemetry table
resource "azurerm_storage_account" "func_sa" {
  name                     = "${var.project_prefix}sa${random_string.suffix.result}"
  resource_group_name      = azurerm_resource_group.rg.name
  location                 = azurerm_resource_group.rg.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
}

resource "azurerm_storage_container" "deployments" {
  name                  = "deployments"
  storage_account_id    = azurerm_storage_account.func_sa.id
  container_access_type = "private"
}

resource "azurerm_storage_table" "measurements" {
  name                 = "measurements"
  storage_account_name = azurerm_storage_account.func_sa.name
}

# Serverless Function App (Flex Consumption plan)
resource "azurerm_service_plan" "plan" {
  name                = "${var.project_prefix}-plan"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  os_type             = "Linux"
  sku_name            = "FC1"
}

data "archive_file" "functions_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../functions"
  output_path = "${path.module}/functions.zip"
}

resource "azurerm_function_app_flex_consumption" "func" {
  name                = "${var.project_prefix}-func-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  service_plan_id     = azurerm_service_plan.plan.id

  storage_container_type      = "blobContainer"
  storage_container_endpoint  = "${azurerm_storage_account.func_sa.primary_blob_endpoint}${azurerm_storage_container.deployments.name}"
  storage_authentication_type = "StorageAccountConnectionString"
  storage_access_key          = azurerm_storage_account.func_sa.primary_access_key

  runtime_name           = "python"
  runtime_version        = "3.11"
  maximum_instance_count = 10
  instance_memory_in_mb  = 2048

  site_config {}

  app_settings = {
    "ServiceBusConnection"  = azurerm_servicebus_namespace.sb.default_primary_connection_string
    "SERVICEBUS_QUEUE_NAME" = azurerm_servicebus_queue.telemetry.name
    "INGEST_API_KEY"        = var.ingest_api_key
    "TABLES_CONNECTION"     = azurerm_storage_account.func_sa.primary_connection_string
    "TABLES_NAME"           = azurerm_storage_table.measurements.name
  }
}

resource "null_resource" "deploy_functions" {
  triggers = {
    zip_hash = data.archive_file.functions_zip.output_base64sha256
    func_id  = azurerm_function_app_flex_consumption.func.id
  }

  provisioner "local-exec" {
    command = "sleep 15 && az functionapp deployment source config-zip --resource-group ${azurerm_resource_group.rg.name} --name ${azurerm_function_app_flex_consumption.func.name} --src ${data.archive_file.functions_zip.output_path} --build-remote true"
  }
}
