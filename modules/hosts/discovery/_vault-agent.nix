{username}: {
  lib,
  pkgs,
  ...
}: let
  addr = "http://127.0.0.1:8200";
  renderedAt = ''# rendered_at={{ timestamp }}\n'';
  # Hermes' opencode-go provider resolves only its native credential variable.
  # Keep the original scoped LiteLLM key for custom/auxiliary routes too.
  hermesEnv = field: ''{{ with secret \"secret/data/home/hermes\" }}{{ .Data.data.${field} | regexReplaceAll \"(?m)^OPENAI_API_KEY=(.*)$\" \"$0\\nOPENCODE_GO_API_KEY=$1\" }}\nOPENCODE_GO_BASE_URL=http://litellm:4000/v1\n{{ end }}'';
  romozinaEnv = ''{{ with secret \"secret/data/home/hermes\" }}{{ .Data.data.SERVER_ENV | regexReplaceAll \"(?m)^(OPENAI_API_KEY|OPENCODE_GO_API_KEY)=.*$\" \"\" }}{{ end }}\n{{ with secret \"secret/data/home/romozina-litellm\" }}OPENAI_API_KEY={{ .Data.data.ROMOZINA_LITELLM_API_KEY }}\n{{ end }}'';
in {
  users.groups.vault-consumers = {};
  users.users.${username}.extraGroups = ["vault-consumers"];

  systemd.services.vault-agent = lib.mkForce {
    description = "OpenBao agent — render runtime secrets from Vault";
    wantedBy = ["multi-user.target"];
    # Do not order after unseal. OpenBao can become usable late (tailnet/bridge
    # race, slow raft replay), and an ordering edge would put that wait in front
    # of multi-user.target. The agent retries AppRole authentication until the
    # store is available; consumers already tolerate a delayed first render.
    # Restart the old process in a single transaction when the HCL changes.
    # Separate stop/start jobs can leave an old agent running between generations.
    stopIfChanged = false;
    restartIfChanged = true;
    startLimitIntervalSec = 0;
    wants = ["openbao-unseal.service"];
    path = [pkgs.bash];
    serviceConfig = {
      Restart = "on-failure";
      RestartSec = "10s";
      Group = "vault-consumers";
      RuntimeDirectory = "vault-agent";
      RuntimeDirectoryMode = "0750";
      Environment = "HOME=/run/vault-agent";
      ExecStart = "${pkgs.openbao}/bin/bao agent -config=${pkgs.writeText "vault-agent.hcl" ''
        pid_file = "/run/vault-agent/pid"
        vault { address = "${addr}" }
        template_config {
          static_secret_render_interval = "5m"
        }
        auto_auth {
          method "approle" {
            mount_path = "auth/approle"
            config = {
              role_id_file_path = "/run/secrets/vault_agent_role_id"
              secret_id_file_path = "/run/secrets/vault_agent_secret_id"
              remove_secret_id_file_after_reading = false
            }
          }
          sink "file" { config = { path = "/run/vault-agent/token", mode = 0640 } }
        }
        template {
          contents = "{{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.incidents }}{{ end }}"
          destination = "/run/vault-agent/discord_webhook_incidents"
          perms = "0440"
        }
        template {
          contents = "{{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.deploys }}{{ end }}"
          destination = "/run/vault-agent/discord_webhook_deploys"
          perms = "0440"
        }
        template {
          contents = "{{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.deploys }}{{ end }}"
          destination = "/run/vault-agent/kindle-release-discord-deploys"
          perms = "0600"
        }
        template {
          contents = "{{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.incidents }}{{ end }}"
          destination = "/run/vault-agent/kindle-release-discord-incidents"
          perms = "0600"
        }
        template {
          contents = "{{ with secret \"secret/data/shared/kindle-release\" }}{\"app_id\":{{ .Data.data.app_id }},\"installation_id\":{{ .Data.data.installation_id }}}{{ end }}"
          destination = "/run/vault-agent/kindle-release-github-app.json"
          perms = "0600"
        }
        template {
          contents = "{{ with secret \"secret/data/shared/kindle-release\" }}{{ .Data.data.private_key_b64 | base64Decode }}{{ end }}"
          destination = "/run/vault-agent/kindle-release-github-app.pem"
          perms = "0600"
        }
        template {
          contents = "{{ with secret \"secret/data/home/github-app-management\" }}KINDLE_RELEASE_CLIENT_ID={{ .Data.data.KINDLE_RELEASE_CLIENT_ID }}\nKINDLE_RELEASE_CLIENT_SECRET={{ .Data.data.KINDLE_RELEASE_CLIENT_SECRET }}\nGITHUB_APP_MANAGEMENT_REFRESH_TOKEN={{ .Data.data.GITHUB_APP_MANAGEMENT_REFRESH_TOKEN }}\n{{ end }}"
          destination = "/run/vault-agent/github-app-management.env"
          perms = "0440"
        }
        template {
          contents = "DISCORD_WEBHOOK_INCIDENTS={{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.incidents }}{{ end }}\nDISCORD_WEBHOOK_DEPLOYS={{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.deploys }}{{ end }}\nSCRUTINY_NOTIFY_URLS={{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.scrutiny }}{{ end }}\nWEBHOOK_GRAFANA_ALERTS_SECRET={{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.argus_webhook_hmac }}{{ end }}\n"
          destination = "/run/vault-agent/discord.env"
          perms = "0440"
        }
        template {
          contents = "${renderedAt}CLOUDFLARE_TUNNEL_TOKEN={{ with secret \"secret/data/home/tunneling\" }}{{ .Data.data.CLOUDFLARE_TUNNEL_TOKEN }}{{ end }}\n"
          destination = "/run/vault-agent/tunneling.env"
          perms = "0440"
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/shared-db\" }}POSTGRES_PASSWORD={{ .Data.data.POSTGRES_PASSWORD }}\nREDIS_PASSWORD={{ .Data.data.REDIS_PASSWORD }}\n{{ end }}"
          destination = "/run/vault-agent/shared-db.env"
          perms = "0440"
          exec {
            command = ["${pkgs.coreutils}/bin/chgrp", "docker", "/run/vault-agent/shared-db.env"]
          }
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/shared-arr\" }}RADARR_API_KEY={{ .Data.data.RADARR_API_KEY }}\nSONARR_API_KEY={{ .Data.data.SONARR_API_KEY }}\nLIDARR_API_KEY={{ .Data.data.LIDARR_API_KEY }}\n{{ end }}"
          destination = "/run/vault-agent/shared-arr.env"
          perms = "0440"
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/shared-grafana\" }}GRAFANA_ADMIN_USER={{ .Data.data.GRAFANA_ADMIN_USER }}\nGRAFANA_ADMIN_PASSWORD={{ .Data.data.GRAFANA_ADMIN_PASSWORD }}\n{{ end }}"
          destination = "/run/vault-agent/shared-grafana.env"
          perms = "0440"
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/media-server\" }}JELLYSTAT_JWT_SECRET={{ .Data.data.JELLYSTAT_JWT_SECRET }}\n{{ end }}"
          destination = "/run/vault-agent/media-server.env"
          perms = "0440"
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/tools\" }}SEARXNG_SECRET_KEY={{ .Data.data.SEARXNG_SECRET_KEY }}\n{{ end }}"
          destination = "/run/vault-agent/tools.env"
          perms = "0440"
          exec {
            command = ["${pkgs.coreutils}/bin/chgrp", "docker", "/run/vault-agent/tools.env"]
          }
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/media\" }}NORDVPN_USER={{ .Data.data.NORDVPN_USER }}\nNORDVPN_PASSWORD={{ .Data.data.NORDVPN_PASSWORD }}\nQBITTORRENT_USER={{ .Data.data.QBITTORRENT_USER }}\nQBITTORRENT_PASSWORD={{ .Data.data.QBITTORRENT_PASSWORD }}\n{{ end }}"
          destination = "/run/vault-agent/media.env"
          perms = "0440"
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/ai-serving\" }}LITELLM_MASTER_KEY={{ .Data.data.LITELLM_MASTER_KEY }}\nLITELLM_SALT_KEY={{ .Data.data.LITELLM_SALT_KEY }}\nLANGFUSE_PUBLIC_KEY={{ .Data.data.LANGFUSE_PUBLIC_KEY }}\nLANGFUSE_SECRET_KEY={{ .Data.data.LANGFUSE_SECRET_KEY }}\nLANGFUSE_SALT={{ .Data.data.LANGFUSE_SALT }}\nLANGFUSE_INIT_USER_PASSWORD={{ .Data.data.LANGFUSE_INIT_USER_PASSWORD }}\nOPENCODE_GO_KEY={{ .Data.data.OPENCODE_GO_KEY }}\nOPENCODE_ZEN_KEY={{ .Data.data.OPENCODE_ZEN_KEY }}\nUI_PASSWORD={{ .Data.data.UI_PASSWORD }}\nMINIO_ROOT_PASSWORD={{ .Data.data.MINIO_ROOT_PASSWORD }}\nCLICKHOUSE_PASSWORD={{ .Data.data.CLICKHOUSE_PASSWORD }}\n{{ end }}"
          destination = "/run/vault-agent/ai-serving.env"
          perms = "0440"
        }
        template {
          contents = "{{ with secret \"secret/data/home/ai-serving\" }}{{ .Data.data.LITELLM_MASTER_KEY }}{{ end }}"
          destination = "/run/vault-agent/litellm-metrics.token"
          perms = "0400"
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/networking\" }}ADGUARD_PASSWORD={{ .Data.data.ADGUARD_PASSWORD }}\nCLOUDFLARE_API_TOKEN={{ .Data.data.CLOUDFLARE_API_TOKEN }}\n{{ end }}"
          destination = "/run/vault-agent/networking.env"
          perms = "0440"
          exec {
            command = ["${pkgs.coreutils}/bin/chgrp", "docker", "/run/vault-agent/networking.env"]
          }
        }
        template {
          contents = "{{ with secret \"secret/data/home/romozinha-conduit\" }}{{ .Data.data.ROMOZINHA_CONDUIT_TOKEN }}{{ end }}"
          destination = "/run/vault-agent/romozinha-conduit.token"
          perms = "0400"
        }
        template {
          contents = "${romozinaEnv}"
          destination = "/run/vault-agent/hermes-agent.env"
          perms = "0400"
        }
        template {
          contents = "{{ with secret \"secret/data/home/romozinha-ntfy\" }}{{ .Data.data.NTFY_PUBLISHER_PASSWORD }}{{ end }}"
          destination = "/run/romozinha-ntfy/password"
          perms = "0400"
          backup = false
          exec {
            command = ["${pkgs.coreutils}/bin/chown", "hermes:hermes", "/run/romozinha-ntfy/password"]
          }
        }
        template {
          contents = "{{ with secret \"secret/data/home/argus-ntfy\" }}{{ .Data.data.ARGUS_NTFY_PASSWORD }}{{ end }}"
          destination = "/run/argus-ntfy/password"
          perms = "0400"
          backup = false
          exec {
            command = ["${pkgs.coreutils}/bin/chown", "hermes:hermes", "/run/argus-ntfy/password"]
          }
        }
        template {
          contents = "${hermesEnv "DAEDALUS_ENV"}"
          destination = "/run/vault-agent/hermes-daedalus.env"
          perms = "0400"
        }
        # Host-only credentials for the PR review poster. Never mounted into the
        # agent container; Hackerman writes JSON and this process owns GitHub.
        template {
          contents = "{{ with secret \"secret/data/home/hermes-pr-review\" }}{{ .Data.data.GH_REVIEW_APP_JSON }}{{ end }}"
          destination = "/run/vault-agent/hermes-pr-review-app.json"
          perms = "0400"
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/hermes-pr-review\" }}GH_REVIEW_UPSTREAM_TOKEN={{ .Data.data.GH_REVIEW_UPSTREAM_TOKEN }}\n{{ end }}"
          destination = "/run/vault-agent/hermes-pr-review-upstream.env"
          perms = "0400"
        }
        # OCR candidate pass for the review collector. Host-side only; the
        # agent container never receives this credential.
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/ocr-review-litellm\" }}OCR_LLM_TOKEN={{ .Data.data.LITELLM_OCR_API_KEY }}\n{{ end }}"
          destination = "/run/vault-agent/hermes-ocr.env"
          perms = "0400"
        }
        template {
          contents = "${hermesEnv "ARGUS_ENV"}WEBHOOK_SECRET={{ with secret \"secret/data/shared/discord\" }}{{ .Data.data.argus_webhook_hmac }}{{ end }}\n"
          destination = "/run/vault-agent/hermes-argus.env"
          perms = "0400"
        }
        template {
          contents = "{{ with secret \"secret/data/home/hermes\" }}{{ .Data.data.WIKI_DEPLOY_KEY }}{{ end }}\n"
          destination = "/run/vault-agent/hermes-wiki.key"
          perms = "0400"
          exec {
            command = ["${pkgs.coreutils}/bin/chown", "hermes:hermes", "/run/vault-agent/hermes-wiki.key"]
          }
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/infra\" }}MINIO_TFSTATE_ROOT_PASSWORD={{ .Data.data.MINIO_TFSTATE_ROOT_PASSWORD }}\nVAULTWARDEN_ADMIN_TOKEN={{ .Data.data.VAULTWARDEN_ADMIN_TOKEN }}\nVAULT_DEV_ROOT_TOKEN={{ .Data.data.VAULT_DEV_ROOT_TOKEN }}\n{{ end }}"
          destination = "/run/vault-agent/infra.env"
          perms = "0440"
          exec {
            command = ["${pkgs.coreutils}/bin/chgrp", "docker", "/run/vault-agent/infra.env"]
          }
        }
        template {
          contents = "{{ with secret \"secret/data/home/harbor\" }}HARBOR_ADMIN_PASSWORD={{ .Data.data.HARBOR_ADMIN_PASSWORD }}\nHARBOR_DB_PASSWORD={{ .Data.data.HARBOR_DB_PASSWORD }}\nHARBOR_ROBOT_USER={{ .Data.data.HARBOR_ROBOT_USER }}\nHARBOR_ROBOT_SECRET={{ .Data.data.HARBOR_ROBOT_SECRET }}\n{{ end }}"
          destination = "/run/vault-agent/harbor.env"
          perms = "0400"
        }
        template {
          contents = "{{ with secret \"secret/data/home/cognee-signing\" }}{{ .Data.data.COSIGN_PRIVATE_KEY }}{{ end }}"
          destination = "/run/vault-agent/cognee-cosign.key"
          perms = "0400"
        }
        template {
          contents = "{{ with secret \"secret/data/home/cognee-signing\" }}{{ .Data.data.COSIGN_PASSWORD }}{{ end }}"
          destination = "/run/vault-agent/cognee-cosign.password"
          perms = "0400"
        }
        template {
          contents = "{{ with secret \"secret/data/home/cognee-harbor-publisher\" }}HARBOR_PUBLISHER_USERNAME={{ .Data.data.HARBOR_PUBLISHER_USERNAME }}\nHARBOR_PUBLISHER_SECRET={{ .Data.data.HARBOR_PUBLISHER_SECRET }}\n{{ end }}"
          destination = "/run/vault-agent/cognee-harbor-publisher.env"
          perms = "0400"
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/ha-harness-litellm\" }}LITELLM_API_KEY={{ .Data.data.LITELLM_API_KEY }}\n{{ end }}{{ with secret \"secret/data/home/ha-harness\" }}HA_HARNESS_TOKEN={{ .Data.data.HA_HARNESS_TOKEN }}\n{{ end }}"
          destination = "/run/vault-agent/ha-harness.env"
          perms = "0440"
          exec {
            command = ["${pkgs.coreutils}/bin/chgrp", "docker", "/run/vault-agent/ha-harness.env"]
          }
        }
        template {
          contents = "${renderedAt}{{ with secret \"secret/data/home/kindle-dash\" }}KINDLE_DASH_CLAUDE_REFRESH_TOKEN={{ .Data.data.KINDLE_DASH_CLAUDE_REFRESH_TOKEN }}\nKINDLE_DASH_CODEX_REFRESH_TOKEN={{ .Data.data.KINDLE_DASH_CODEX_REFRESH_TOKEN }}\nKINDLE_DASH_HA_TOKEN={{ .Data.data.KINDLE_DASH_HA_TOKEN }}\nKINDLE_DASH_OPENCODE_AUTH_COOKIE={{ .Data.data.KINDLE_DASH_OPENCODE_AUTH_COOKIE }}\n{{ end }}"
          destination = "/run/vault-agent/kindle-dash.env"
          perms = "0440"
          exec {
            command = ["${pkgs.coreutils}/bin/chgrp", "docker", "/run/vault-agent/kindle-dash.env"]
          }
        }
        template {
          contents = "{{ with secret \"secret/data/home/buzz\" }}{{ .Data.data.OWNER_PRIVATE_KEY }}{{ end }}\n"
          destination = "/run/vault-agent/buzz-owner.key"
          perms = "0440"
        }
      ''}";
    };
  };
}
