{config, ...}: {
  # Keep recovery, hardware diagnostics and the interactive SSH shell on every host.
  flake.modules.nixos.packages-shared = {pkgs, ...}: {
    environment.systemPackages = with pkgs; [
      git
      vim
      rsync
      sqlite
      openssl
      fzf
      zoxide
      ripgrep
      fd
      direnv
      just
      coreutils
      util-linux
      file
      gawk
      lsof
      duf
      dust
      ncdu
      eza
      p7zip
      wget
      curl
      gping
      unzip
      zip
      zstd
      clamav
      nix-output-monitor
      nix-tree
      btrfs-progs
      btrfs-snap
      dmidecode
      lshw
      smartmontools
      usbutils
      lm_sensors
      psmisc
      htop
      sops
      cifs-utils
      samba
      fuse3
      nfs-utils
      sshuttle
      lazygit
      lazydocker
      fastfetch
      starship
      yazi
      unar
    ];
  };

  # Voyager gets docker-compose from orchestration when it declares its stacks.
  flake.modules.nixos.packages-toolbox = {
    pkgs,
    lib,
    ...
  }: let
    kubeAliases = {
      k = "kubectl";
      k9 = "k9s";
      kct = "kubectx";
      kns = "kubens";
      kubelc = "kubelogin convert-kubeconfig -l azurecli";
    };
  in {
    environment.systemPackages = with pkgs;
      [
        xh
        gnumake
        gdb
        gcc
        pkg-config
        alejandra
        coreutils-prefixed
        uutils-coreutils-noprefix
        dua
        grpcurl
        nix-btm
        nix-du
        nix-melt
        nix-prefetch-github
        nix-search
        nix-top
        nix-update
        nix-web
        nil
        nixd
        nixfmt
        statix
        dool
        inxi
        read-edid
        upower
        evtest
        stress
        hyperfine
        nmon
        zfxtop
        kmon
        atuin
        powertop
        imagemagick
        exiftool
        ffmpegthumbnailer
        fontpreview
        poppler
        devenv
        gh
        ffmpeg
        onefetch
        cpufetch
        ramfetch
        starfetch
        octofetch
        speedtest-rs
      ]
      ++ lib.optionals pkgs.stdenv.hostPlatform.isx86_64 [
        rar
        terraform
        terraform-ls
        terragrunt
        tenv
        docker-compose
        kubectl
        kubelogin
        kubectx
        k9s
        kubernetes-helm
        helmfile
        azure-storage-azcopy
        minikube
        ngrok
      ];
    home-manager.users.${config.username}.programs = lib.mkIf pkgs.stdenv.hostPlatform.isx86_64 {
      bash.shellAliases = kubeAliases;
      zsh.shellAliases =
        kubeAliases
        // {
          # kubectl
          kg = "kubectl get";
          kd = "kubectl describe";
          kaf = "kubectl apply -f";
          kdel = "kubectl delete";
          kl = "kubectl logs";
          klf = "kubectl logs -f";
          kex = "kubectl exec -it";
          kgp = "kubectl get pods";
          kgs = "kubectl get svc";
          kgn = "kubectl get nodes";
        };
    };
  };
}
