{
  config,
  inputs,
  ...
}: let
  m = config.flake.modules;
in {
  configurations.nixos.orion.module = {
    pkgs,
    lib,
    modulesPath,
    ...
  }: {
    imports = [
      (modulesPath + "/installer/scan/not-detected.nix")
      m.nixos.profile-disko
      inputs.jovian.nixosModules.default
      m.nixos.packages-toolbox
      m.nixos.opencode-client
      m.nixos.systemd-boot-counting
      m.nixos.orion-hardware
      m.nixos.postgres-copy-target
      m.nixos.orion-networking
      # desktop-ish concerns orion needs without the full profile-desktop:
      # qwerty-fr layout, steam-hardware udev (jovian), rootless podman,
      # udisks2/gvfs for removable media on the HTPC
      m.nixos.xserver
      m.nixos.peripherals
      m.nixos.containers
      m.nixos.file-systems
      m.nixos.orion-containers
      m.nixos.orion-jovian
      m.nixos.orion-sunshine
      m.nixos.hyprland
      m.nixos.audio
      m.nixos.bluetooth
      m.nixos.xdg-portal
      m.nixos.fonts
      m.nixos.pangolin-newt
      m.nixos.alloy
      m.nixos.alloy-containers
      m.nixos.nix-cache
      m.nixos.kepler-nfs
      m.nixos.orchestration
      m.nixos.orion-compose
      m.nixos.orion-parakeet
      m.nixos.orion-whisper
      m.nixos.orion-pqnld
      m.nixos.power-desktop
      m.nixos.lact
      m.nixos.orion-lact
      m.nixos.btrfs-snapshots
      m.nixos.sccache-cache
      m.nixos.sccache-dist
      m.nixos.orion-wazuh-agent
    ];

    # Retire only the managed ignore symlinks left by the removed module.
    system.activationScripts.retireSyncthingIgnoreLinks = {
      deps = ["users"];
      text = ''
        ${pkgs.util-linux}/bin/runuser -u ${config.username} -- \
          ${pkgs.coreutils}/bin/env PATH=${pkgs.coreutils}/bin \
          ${pkgs.bash}/bin/bash ${../../../scripts/retire-syncthing-stignore.sh} \
          "/home/${config.username}/Downloads/.stignore" stignore \
          "/home/${config.username}/Documents/.stignore" syncthing-orion-ignore \
          "/home/${config.username}/.kube/.stignore" stignore \
          "/home/${config.username}/tofu-state-backup/.stignore" stignore-sync-all
      '';
    };

    # Fleet default (modules/services/logrotate.nix) caps the journal at 50M,
    # which rotated away the 03:00 nix-cache-builder failure before it could be
    # read. Override for this host: the builder emits ~40 min of Nix output and
    # is the fleet's only failing-on-schedule unit.
    services.journald.settings.Journal = lib.mkForce {
      Audit = "keep";
      Storage = "persistent";
      SystemMaxUse = "2G";
      SystemKeepFree = "1G";
      MaxRetentionSec = "1month";
    };

    # Host the fleet's shared sccache (dev-loop cargo) cache on the tailnet.
    services.sccacheCache.enable = true;

    # NetworkManager owns the host uplink. networkd only owns auxiliary links,
    # so its wait-online service cannot establish host readiness and times out.
    systemd.network.wait-online.enable = false;

    # GPU profile: "training" (stock mem 1258 + 230W) while running local LoRA —
    # the +9.3% mem OC of the "inference" profile triggers the data-fabric-sync-
    # flood under sustained training. Flip back to "inference" for 24/7 llama-chat
    # throughput once training runs are done.
    orionGpu.profile = "training";

    # Per-container metrics from the loopback prometheus-podman-exporter stack.
    homelab.alloy.podmanExporter = true;

    # Rollback guard: orion is the fleet binary cache + build offload target.
    modules.upgradeHealthCheck.extraCriticalUnits = [
      "nix-serve.service"
    ];

    home-manager.users.${config.username} = {
      imports = [
        m.home.theme
        m.home.orion-ssh
        m.home.hyprland
        m.home.fonts
        m.home.claude-code
        m.home.codex
        m.home.opencode
        m.home.nvim
        m.home.herdr
        m.home.tmux
        m.home.tuicr
      ];
    };

    system.stateVersion = "25.11";
    nixpkgs.hostPlatform = "x86_64-linux";
    hardware.cpu.amd.updateMicrocode = true;
    # Desktop/HTPC group kernel. Was `linuxPackages_latest`, which forked a new
    # kernel series on every nixpkgs bump; 7.3 is the same image today and is
    # already built on cache.nixos.org.
    boot.kernelPackages = pkgs.linuxPackages_7_3;

    # Build aarch64 (the `archinaut` RPi3 print host) under qemu so its closure
    # and SD image can be produced here and substituted to the Pi.
    boot.binfmt.emulatedSystems = ["aarch64-linux"];

    boot = {
      kernelParams = [
        "nohibernate"
        # RDNA4 + MoE hybrid offload tuning (see servarr/machines/orion/KERNEL-TUNING.md).
        # Defeat PCIe ASPM latency on host->GPU weight/activation transfers.
        # NOTE: the kernel boolean `pcie_aspm=` only takes `off`/`force`; the
        # policy is set via the module parameter `pcie_aspm.policy=`.
        "pcie_aspm.policy=performance"
        # Force 2MB pages for CPU-side MoE shard tensors; trims TLB pressure.
        "transparent_hugepage=always"
        # Unlock amdgpu power-management features (CoreCtrl/LACT controls).
        "amdgpu.ppfeaturemask=0xffffffff"
        # Disable deep CPU C-states. The "uncorrected error caused a data fabric
        # sync flood event" (reset reason 0x08000800) that hard-resets the box
        # under sustained ROCm LoRA load is an Infinity-Fabric/SoC machine-check,
        # not a GPU defect — it's triggered by C-state/power-transition edges and
        # is the documented top fix on AMD Ryzen + Linux (stable on Windows). Cap
        # at C1 to stop the fabric idle/wake churn while a compute job runs.
        # Fuller fix (PBO off, EXPO/RAM OC off, AGESA update) needs BIOS.
        "processor.max_cstate=1"
        # NOTE: `pci=realloc=on` was tried here and bricked boot — the kernel
        # tried to reassign BARs without firmware-reserved 64-bit MMIO above
        # 4 GiB and something downstream (NVMe/NIC enumeration) hung. ReBAR
        # is now deferred to a BIOS change (KERNEL-TUNING-DEFERRED.md D5)
        # — `Above 4G Decoding` + `Re-Size BAR Support` must be toggled in
        # BIOS first; software cannot work around the missing MMIO window.
      ];
      kernel.sysctl = {
        # Reboot after Oops or detected CPU lockups; kernel corruption cannot safely continue.
        "kernel.panic" = 10;
        "kernel.panic_on_oops" = 1;
        "kernel.watchdog" = 1;
        "kernel.nmi_watchdog" = lib.mkForce 1;
        "kernel.softlockup_panic" = 1;
        "kernel.hardlockup_panic" = 1;
        "kernel.watchdog_thresh" = 30;
        # 125 GiB RAM + zramSwap disabled below: keep anon pages resident, avoid
        # any swap activity racing with VRAM eviction during long-ctx inference.
        "vm.swappiness" = 1;
        # Steam games hit AC-locked atomics; default split-lock penalty
        # (warn+sleep) stutters game threads. Disable on a single-user HTPC.
        "kernel.split_lock_mitigate" = 0;
      };
      # Bootloader: systemd-boot + boot-counting via the systemd-boot-counting
      # module imported above (grub off, panic=10). Migrated GRUB → systemd-boot
      # 2026-07-03; /boot is the vfat ESP; cap at 2 generations for the 512M ESP.
      loader = {
        efi.canTouchEfiVariables = true;
        systemd-boot.configurationLimit = 2;
        timeout = 3;
      };
    };

    services.btrfs.autoScrub.enable = true;
    environment.systemPackages = [pkgs.nvd];

    # Allow laptop's nix-builder root key and Galaxy S25 Termius access.
    users.users.${config.username}.openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIInTVlltDh3Q+FTusCXKsQ4Dr0pzpQHH4dAlcGXj0FPY nix-builder@laptop"
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHzKv0yi/MC6TpRB3w2BAGYJw1gELHQSJuna9r8d0j8/"
    ];

    # zramSwap intentionally disabled: 125 GiB host RAM covers the model
    # service + CPU-side MoE shards + containers. vm.swappiness=1 above assumes
    # no swap competes with VRAM eviction during long-context inference.
    zramSwap.enable = false;

    # earlyoom from m.nixos.maintenance sets freeSwapThreshold=10. earlyoom
    # 1.9 refuses any non-zero swap threshold when swap_total=0 ("value X
    # exceeds limit 0") and the NixOS option clamps to 1..100, so we cannot
    # zero it. Just disable earlyoom on Orion: 125 GiB RAM + no swap + kernel
    # OOM killer covers the residual risk, and freeMemThreshold=5 isn't
    # load-bearing on a single-purpose inference host.
    services.earlyoom.enable = lib.mkForce false;

    # bpftune (also from m.nixos.maintenance) auto-tunes vm.* sysctls under
    # observed memory pressure. It can silently raise vm.swappiness above 1
    # and reset vm.vfs_cache_pressure toward the kernel default, undoing the
    # static tuning above. Disable on Orion: the swap-avoidance + cache
    # retention invariants must not be re-tuned at runtime during inference.
    services.bpftune.enable = lib.mkForce false;

    # Cache warming is the only sustained multi-hour build on an inference host.
    # History: the 89 min ceiling killed the 2026-10-25 run (27.7 G peak); the
    # 179 min ceiling killed the 2026-10-26 run at 05:59; the 359 min ceiling
    # killed the 2026-10-27, 2026-10-28 and 2026-11-20 runs at 08:59, still
    # building.
    #
    # The 2026-11-20 run settled the constraint: 5h59m wall for 10,033 s of CPU
    # (0.47 of 32 threads) with a 43.0 G memory peak against a 40 G MemoryHigh.
    # The box was otherwise idle and reclaiming the whole time, so the earlier
    # "single slow derivation" reading was wrong: one job at a time was waiting
    # on memory pressure, not on its own thread count.
    #
    # Give it memory headroom (Orion has 125.7 GiB; 85 GiB was available during
    # the run) and one more job: 2 x 6 threads inside the same 2100% quota.
    # One step, not three, because the 43 G peak is a single-derivation figure
    # and two concurrent peaks are already close to the 56 G high-water mark.
    # MemoryMax is the hard ceiling — if parallel peaks bind, the cgroup kills
    # the build, not inference. Nice keeps the warm behind the desktop session;
    # IOWeight is deliberately unset (io.weight only orders sibling cgroups,
    # and the desktop lives in user.slice, not system.slice).
    systemd.services.nix-cache-builder = {
      environment.NIX_CONFIG = ''
        max-jobs = 2
        cores = 6
      '';
      serviceConfig = {
        CPUQuota = "2100%";
        MemoryHigh = "56G";
        MemoryMax = "72G";
        Nice = 10;
        TimeoutStartSec = "359min";
        TimeoutStopSec = "1min";
        KillMode = "control-group";
        SendSIGKILL = true;
      };
    };

    # Pin all amdgpu IRQs to CPU0 so the 16-thread inference pool on cores
    # 1..15 keeps its L2/L3 hot. IRQ numbers change across reboots so resolve
    # them at service start, not at eval.
    # Pin amdgpu IRQs once amdgpu has registered with the kernel. amdgpu is
    # loaded from the initrd, so by multi-user.target the IRQ lines exist in
    # /proc/interrupts — no After= ordering needed. (A previous version
    # ordered after systemd-udev-settle.service, but that unit is not pulled
    # into the multi-user.target dependency graph on modern NixOS, making
    # the ordering hint a no-op.)
    systemd.services.amdgpu-irq-pin = {
      description = "Pin amdgpu IRQs to CPU0 for inference cache locality";
      wantedBy = ["multi-user.target"];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
      };
      script = ''
        for irq in $(${pkgs.gnugrep}/bin/grep amdgpu /proc/interrupts | ${pkgs.gawk}/bin/awk -F: '{print $1}' | ${pkgs.coreutils}/bin/tr -d ' '); do
          echo 0 > /proc/irq/$irq/smp_affinity_list || true
        done
      '';
    };

    system.autoUpgrade = {
      enable = true;
      flake = "git+https://github.com/ErikBPF/desktop-nixos?ref=main#orion";
      # boot (not live switch): a nightly kernel/GPU-driver bump activated live
      # mismatches the running module. Staging for next boot + rebooting in-window
      # keeps kernel and driver in lockstep. Stage nightly; reboot during a
      # reviewed maintenance window so persistent work is not interrupted.
      operation = "boot";
      flags = ["--show-trace"];
      allowReboot = false;
      dates = "04:00";
    };

    services.openssh.enable = true;
  };
}
