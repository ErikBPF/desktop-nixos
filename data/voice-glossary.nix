let
  # One source for the whisper prompt and the parakeet hotword file.
  terms = [
    "Azure CLI"
    "Spark"
    "PySpark"
    "Spark Connect"
    "Databricks"
    "Unity Catalog"
    "metastore"
    "Delta Lake"
    "Iceberg"
    "Airflow"
    "dags"
    "DAGs"
    "Kafka"
    "Kubernetes"
    "AKS"
    "Argo CD"
    "Terraform"
    "Terragrunt"
    "OpenTofu"
    "Helm"
    "kubectl"
    "Key Vault"
    "Managed Identity"
    "Service Principal"
    "Entra ID"
    "storage account"
    "private endpoint"
    "Redis"
    "Valkey"
    "LiteLLM"
    "OpenBao"
    "Harbor"
    "Grafana"
    "NixOS"
    "Hyprland"
    "bronze"
    "silver"
    "gold"
  ];
in {
  inherit terms;
  hotwords = ["Azure CLI" "Airflow" "dags" "DAGs"];
  prompt =
    "Ditado técnico em português com termos em inglês: "
    + builtins.concatStringsSep ", " terms
    + ".";
}
