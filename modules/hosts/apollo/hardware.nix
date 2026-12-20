_: {
  flake.modules.nixos.apollo-hardware = {
    config,
    lib,
    pkgs,
    ...
  }: {
    boot.kernelPackages = lib.mkForce pkgs.linuxPackages_7_3;
    boot.initrd.availableKernelModules = ["xhci_pci" "ehci_pci" "ahci" "usb_storage" "sd_mod"];
    # Blackwell-only host: the RTX 5060 Ti pair requires the open kernel modules.
    boot.initrd.kernelModules = ["nvidia"];
    boot.kernelModules = ["kvm-intel" "nvidia" "nvidia_modeset" "nvidia_uvm" "nvidia_drm"];
    boot.blacklistedKernelModules = ["nouveau"];

    services.xserver.videoDrivers = ["nvidia"];
    hardware.graphics = {
      enable = true;
      enable32Bit = true;
    };

    hardware.nvidia = {
      open = true;
      modesetting.enable = true;
      powerManagement.enable = false;
      powerManagement.finegrained = false;
      nvidiaSettings = false;
      nvidiaPersistenced = true;
      package = config.boot.kernelPackages.nvidiaPackages.stable;
    };

    hardware.nvidia-container-toolkit.enable = true;

    # Per-model power ceilings with firmware-managed clocks. Reset old clock
    # locks when applying policy; these controls do not program an undervolt.
    systemd.services.nvidia-conservative-clocks = {
      description = "Apply NVIDIA power limits and restore default clocks";
      wantedBy = ["multi-user.target"];
      after = ["nvidia-persistenced.service"];
      requires = ["nvidia-persistenced.service"];
      path = [config.hardware.nvidia.package.bin];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
      };
      script = builtins.readFile ./_gpu-power.sh;
    };

    # Do not publish GPU container devices if applying their limits failed.
    systemd.services.nvidia-container-toolkit-cdi-generator = {
      after = ["nvidia-conservative-clocks.service"];
      requires = ["nvidia-conservative-clocks.service"];
    };

    environment.systemPackages = [pkgs.nvtopPackages.nvidia];

    networking.useDHCP = lib.mkDefault false;
    hardware.cpu.intel.updateMicrocode = lib.mkDefault config.hardware.enableRedistributableFirmware;

    # Observed 2026-08-29. Both old installations are intentionally replaced by
    # one rebuildable Btrfs RAID1 system. The installer USB is not represented.
    disko.devices.disk = {
      ssd1 = {
        type = "disk";
        device = "/dev/disk/by-id/ata-KINGSTON_SA400S37240G_50026B7783B9EE25";
        content = {
          type = "gpt";
          partitions.mirror = {
            size = "100%";
            content.type = "btrfs";
          };
        };
      };

      ssd2 = {
        type = "disk";
        device = "/dev/disk/by-id/ata-KINGSTON_SA400S37240G_50026B76831D2524";
        content = {
          type = "gpt";
          partitions = {
            ESP = {
              label = "boot";
              name = "ESP";
              size = "2G";
              type = "EF00";
              content = {
                type = "filesystem";
                format = "vfat";
                mountpoint = "/boot";
                mountOptions = ["defaults"];
              };
            };
            root = {
              size = "100%";
              content = {
                type = "btrfs";
                extraArgs = [
                  "-L"
                  "nixos"
                  "-f"
                  "-d"
                  "raid1"
                  "-m"
                  "raid1"
                  "/dev/disk/by-id/ata-KINGSTON_SA400S37240G_50026B7783B9EE25-part1"
                ];
                subvolumes = {
                  "/root" = {
                    mountpoint = "/";
                    mountOptions = ["subvol=root" "compress=zstd" "noatime"];
                  };
                  "/home" = {
                    mountpoint = "/home";
                    mountOptions = ["subvol=home" "compress=zstd" "noatime"];
                  };
                  "/nix" = {
                    mountpoint = "/nix";
                    mountOptions = ["subvol=nix" "compress=zstd" "noatime"];
                  };
                  "/log" = {
                    mountpoint = "/var/log";
                    mountOptions = ["subvol=log" "compress=zstd" "noatime"];
                  };
                };
              };
            };
          };
        };
      };
    };

    fileSystems."/var/log".neededForBoot = true;
  };
}
