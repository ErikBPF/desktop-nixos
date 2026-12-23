{self, ...}: let
  storage = builtins.readFile ../../scripts/postgres-storage.sh;
  account = "svc-discovery-orion-pgbackup";
in {
  flake.modules.nixos.postgres-copy-target = {pkgs, ...}: let
    receiver = pkgs.writeShellScript "postgres-receiver" ''
      export PATH=${pkgs.lib.makeBinPath [pkgs.coreutils pkgs.util-linux]}
      set -- orion serve
      ${storage}
      bind=--bind
      if [[ $access == read ]]; then bind=--ro-bind; fi
      exec ${pkgs.bubblewrap}/bin/bwrap --die-with-parent --unshare-all \
        --dev /dev --ro-bind /nix/store /nix/store --ro-bind /etc/passwd /etc/passwd \
        "$bind" "$repo" /backup --chdir /backup \
        ${pkgs.openssh}/libexec/sftp-server -u 077
    '';
  in {
    users.groups.${account} = {};
    users.users.${account} = {
      isSystemUser = true;
      group = account;
      shell = pkgs.bashInteractive;
      openssh.authorizedKeys.keys = [
        ''restrict,command="${receiver}" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHyqsp2/ZiSCpy4GvlinfYw/BQWMj/xzH2V/7gk6e93N svc-discovery-orion-pgbackup''
      ];
    };
    systemd.services.postgres-backup-directory = {
      wantedBy = ["multi-user.target"];
      unitConfig.RequiresMountsFor = "/projects";
      path = [pkgs.util-linux pkgs.coreutils];
      serviceConfig.Type = "oneshot";
      script = ''
        set -- orion
        ${storage}
        install -d -m 0700 -o ${account} -g ${account} "$repo"
      '';
    };
  };

  flake.modules.nixos.postgres-copies = {
    config,
    lib,
    pkgs,
    ...
  }: let
    secrets = config.sops.secrets;
    secret.sopsFile = self + "/secrets/sops/secrets.yaml";
    job = name: schedule: body: {
      systemd.timers.${name} = lib.mkIf (schedule != null) {
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = schedule;
          Persistent = true;
          RandomizedDelaySec = "10m";
        };
      };
      systemd.services.${name} = {
        after = ["network-online.target" "docker.service"];
        wants = ["network-online.target" "docker.service"];
        path = with pkgs; [coreutils util-linux restic openssh jq docker perl];
        serviceConfig = {
          Type = "oneshot";
          UMask = "0077";
          TimeoutStartSec = "6h";
          Nice = 15;
          CacheDirectory = "postgres-copies";
        };
        environment.RESTIC_CACHE_DIR = "/var/cache/postgres-copies";
        script = ''
          set -euo pipefail
          exec 9>/run/postgres-copies.lock
          flock -w 14400 9
          ${body}
          dir=/var/lib/node-exporter-textfile
          tmp=$(mktemp "$dir/.postgres.XXXXXXXX")
          echo 'discovery_postgres_last_success_seconds{task="${name}"} '$(date +%s) >"$tmp"
          chmod 0644 "$tmp"
          mv "$tmp" "$dir/${name}.prom"
        '';
      };
    };
    destination = target: access: ''
      RESTIC_PASSWORD=$(cat ${secrets."restic_postgres_${target}_password".path})
      export RESTIC_PASSWORD
      ${
        if target == "media"
        then ''
          set -- media ${access}
          ${storage}
          export RESTIC_REPOSITORY="$repo"
        ''
        else ''
          export RESTIC_REPOSITORY=sftp:postgres-orion:/backup/repo
        ''
      }
    '';
    copy = target: action: ''
      ${destination target "write"}
      ${builtins.readFile ../../scripts/postgres-source.sh}
      set -- ${action}
      ${builtins.readFile ../../scripts/postgres-copy.sh}
    '';
  in
    lib.mkMerge [
      {
        sops.secrets.restic_postgres_media_password = secret;
        sops.secrets.restic_postgres_orion_password = secret;
        sops.secrets.restic_postgres_orion_ssh_key = secret;
        programs.ssh.extraConfig = ''
          Host postgres-orion
            HostName 100.72.85.73
            Port 2222
            User ${account}
            HostKeyAlias postgres-orion
            IdentityFile ${secrets.restic_postgres_orion_ssh_key.path}
            IdentitiesOnly yes
            BatchMode yes
            StrictHostKeyChecking yes
            UserKnownHostsFile ${pkgs.writeText "postgres-orion-known-hosts" "postgres-orion ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAdaVn+4eIM6ogsg5KsMbhCXAX7fK5n1xoqMEl6endXh\n"}
            ConnectTimeout 15
            ServerAliveInterval 30
            ServerAliveCountMax 3
        '';
      }
      (job "postgres-copy-media" "*-*-* 03:15:00 UTC" (copy "media" "sync"))
      (job "postgres-copy-orion" "*-*-* 04:15:00 UTC" (copy "orion" "sync"))
      (job "postgres-init-media" null (copy "media" "init"))
      (job "postgres-init-orion" null (copy "orion" "init"))
      (job "postgres-rehearsal" "Sat *-*-* 06:15:00 UTC" ''
        ${destination "media" "read"}
        ${builtins.readFile ../../scripts/postgres-rehearsal.sh}
      '')
    ];
}
