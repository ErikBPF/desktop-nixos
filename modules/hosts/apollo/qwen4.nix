{config, ...}: {
  flake.modules.nixos.apollo-qwen4 = {pkgs, ...}: let
    root = "/mnt/data/ai/basalt/qwen4-6c9e40bab";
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
          gpu = "0,1";
          gpu-mode = "peer";
          gpu-share = "1,1";
          max-context = 8192;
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
        [[ $(findmnt -n -o UUID /mnt/data) == f87b86ad-82ab-4187-bc84-66ea618e0c3a ]]
        cd ${root}
        [[ -z $(find . -type l -print -quit) ]]
        test -x bin/basalt
        sha256sum --check <<'SUMS'
        1b4594cda8b9d3daf881becbc20b94236023ae4596630bf0d6c2e2f8d41b5b00  bin/basalt
        26968c2e6912871244d0d90df0dfb71a1343011e128553ab6cbde73f876a3c29  lib/libcublasLt.so.13
        3768b4bc18ed40d2c88a84505721fe13a12a0e33276db172066166653efb4a76  lib/libcublas.so.13
        778df7779c28e74c9b03d2a7bf97badbd520fed5ac4b6a292a0dda1afb6ec749  lib/libcudart.so.13
        09bc931b1a7b8e2544fcc2b9d8c567f72e778fd4b4cbad0d7c21f7a74e3d07c0  ${model}
        SUMS
        digest=$(find serve tools data uv.lock -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum)
        [[ $digest == 'c88a042e0643e193f3c1da262300174a32e4cb88057842c13a9218330567648b  -' ]]
        ${engine} --list-flags >/dev/null
      '';
    };
    warmup = pkgs.writeShellScript "apollo-qwen4-warmup" ''
      set -euo pipefail
      ${pkgs.curl}/bin/curl -fsS --retry 30 --retry-connrefused --retry-delay 1 --max-time 180 \
        --json '{"model":"qwen4","messages":[{"role":"user","content":"hello"}],"max_tokens":1,"temperature":0,"chat_template_kwargs":{"enable_thinking":false}}' \
        http://127.0.0.1:18641/v1/chat/completions | ${pkgs.jq}/bin/jq -e '.choices | length == 1' >/dev/null
    '';
  in {
    environment.systemPackages = [check];
    systemd.services.apollo-qwen4 = {
      description = "Apollo Qwen4-35B-A3B NVFP4 on Basalt";
      conflicts = ["apollo-ai.service"];
      after = ["apollo-ai.service" "apollo-ai-storage.service" "nvidia-conservative-clocks.service"];
      requires = ["apollo-ai-storage.service" "nvidia-conservative-clocks.service"];
      unitConfig.RequiresMountsFor = "/mnt/data";
      environment = {
        CUDA_VISIBLE_DEVICES = "0,1";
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
