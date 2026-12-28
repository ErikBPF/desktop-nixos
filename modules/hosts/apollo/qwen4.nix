{config, ...}: {
  flake.modules.nixos.apollo-qwen4 = {pkgs, ...}: let
    root = "/var/lib/basalt/qwen4-0.11.0-compact";
    model = "Qwen4-35B-A3B-NVFP4.basalt";
    python = pkgs.python312.withPackages (p: with p; [numpy jinja2 regex pyyaml tqdm pillow pypdf psutil]);
    # Use the deployed system's loader even after the build host's glibc is collected.
    engine = pkgs.writeShellScript "basalt-qwen4" ''
      export LD_LIBRARY_PATH="${root}/lib:/run/opengl-driver/lib:${pkgs.stdenv.cc.cc.lib}/lib"
      exec ${pkgs.stdenv.cc.bintools.dynamicLinker} ${root}/bin/basalt "$@"
    '';
    profile = pkgs.writeText "apollo-qwen4.json" (builtins.toJSON {
      version = 2;
      server = {
        host = "127.0.0.1";
        port = 18641;
        totals-file = "off";
      };
      models = [
        {
          model = "${root}/${model}";
          alias = "qwen4";
          # /proc/self/exe resolves to the ELF loader, outside the staged data tree.
          expert-profile = "${root}/data/profiles/qwen4exp-40x256.prof";
          gpu = "0,1";
          gpu-mode = "peer";
          gpu-share = "1,1";
          max-context = 262144;
          max-running = 2;
          kv-pool = "full";
          kv = "int8";
          ple-io = "ram";
          drafter = "dflash2";
          spec = 8;
          reproducible = true;
          adapt-swaps = 0;
          peer-adapt-swaps = 0;
          prompt-cache-root = 2048;
        }
      ];
    });
    # Run this before switching GPU ownership. Recheck at every service start.
    check = pkgs.writeShellApplication {
      name = "apollo-qwen4-check";
      runtimeInputs = [pkgs.coreutils pkgs.findutils pkgs.util-linux];
      text = ''
        [[ $(findmnt -n -o FSTYPE -T ${root}) == btrfs ]]
        cd ${root}
        [[ -z $(find . -type l -print -quit) ]]
        test -x bin/basalt
        ${builtins.readFile ./_qwen4-libs.sh}
        sha256sum --check <<'SUMS'
        cf9eb62e2a1bccf7abac37855de5bbb34d83b9b9178ae56b57d17555750646f8  bin/basalt
        09bc931b1a7b8e2544fcc2b9d8c567f72e778fd4b4cbad0d7c21f7a74e3d07c0  ${model}
        SUMS
        digest=$(find serve tools data uv.lock -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum)
        [[ $digest == '7bc4b325a3efd8cbb088d3f0633b5d882a014c55d93b599cefa479257dc16886  -' ]]
        ${engine} --list-flags >/dev/null
      '';
    };
    descriptor = pkgs.writeText "qwen4.json" (builtins.toJSON {
      readout = "lettered";
      letters = "abcdefghijklmnopqrstuvwxyz";
      specific_token_scores = true;
      max_top_k = 64;
      enable_thinking = false;
      allow_partial_readout = false;
      chat_template = null;
    });
    models = pkgs.linkFarm "apollo-pqnld-models" [
      {
        name = "qwen4.json";
        path = descriptor;
      }
    ];
    warmup = pkgs.writeShellScript "apollo-qwen4-warmup" ''
      set -euo pipefail
      ${pkgs.curl}/bin/curl -fsS --retry 30 --retry-connrefused --retry-delay 1 --max-time 180 \
        --json '{"model":"qwen4","messages":[{"role":"user","content":"hello"}],"max_tokens":1,"temperature":0,"chat_template_kwargs":{"enable_thinking":false}}' \
        http://127.0.0.1:18641/v1/chat/completions | ${pkgs.jq}/bin/jq -e '.choices | length == 1' >/dev/null
    '';
  in {
    systemd.services.apollo-pqnld = {
      wantedBy = ["apollo-qwen4.service"];
      after = ["apollo-qwen4.service"];
      partOf = ["apollo-qwen4.service"];
      requires = ["apollo-qwen4.service"];
      serviceConfig = {
        DynamicUser = true;
        Restart = "on-failure";
        ExecStart = "${pkgs.pqnld}/bin/pqnld-rs --engine-kind vllm --vllm-url http://127.0.0.1:18641 --model qwen4 --descriptor qwen4 --models-dir ${models} --host 127.0.0.1 --port 18642";
      };
    };

    # Tailscale can accept traffic before the host firewall. Restrict the caller here.
    systemd.services.nginx = {
      after = ["tailscaled-autoconnect.service"];
      wants = ["tailscaled-autoconnect.service"];
    };
    services.nginx = {
      enable = true;
      virtualHosts."apollo-qwen4" = {
        listen = [
          {
            addr = config.flake.fleet.hosts.apollo.tailscaleIp;
            port = 18643;
          }
        ];
        extraConfig = ''
          allow ${config.flake.fleet.hosts.discovery.tailscaleIp};
          deny all;
          proxy_read_timeout 600s;
          proxy_set_header Authorization "";
        '';
        locations."= /v1/chat/completions".proxyPass = "http://127.0.0.1:18641/v1/chat/completions";
        locations."= /pqnld/v1/chat/completions".proxyPass = "http://127.0.0.1:18642/v1/chat/completions";
        locations."/".return = "404";
      };
    };
    environment.systemPackages = [check];
    systemd.services.apollo-qwen4 = {
      description = "Apollo Qwen4-35B-A3B NVFP4 on Basalt";
      wantedBy = ["multi-user.target"];
      conflicts = ["apollo-ai.service"];
      after = ["apollo-ai.service" "nvidia-conservative-clocks.service"];
      requires = ["nvidia-conservative-clocks.service"];
      environment = {
        CUDA_VISIBLE_DEVICES = "0,1";
        BASALT_QWEN4_CHAT_INSTRUCTION = "Default to short, direct replies. Answer simple questions in up to three sentences without headings. For code, give one compact block and a few simple assertions if tests are requested. Omit commentary and docstrings. Follow explicit requests for detail, format or tools. Preserve all facts, constraints and negations in rewrites.";
        HOME = "/var/cache/apollo-qwen4";
      };
      serviceConfig = {
        User = config.username;
        WorkingDirectory = root;
        CacheDirectory = "apollo-qwen4";
        ProtectHome = true;
        ProtectSystem = "strict";
        PrivateTmp = true;
        NoNewPrivileges = true;
        TimeoutStartSec = "15min";
        ExecStartPost = warmup;
        ExecStartPre = "${check}/bin/apollo-qwen4-check";
        ExecStart = "${python}/bin/python3 -Bs ${root}/serve/server.py --engine-bin ${engine} --config ${profile}";
      };
    };
  };
}
