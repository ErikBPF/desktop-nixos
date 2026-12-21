{config, ...}: let
  m = config.flake.modules;
in {
  configurations.nixos.vanguard.module = {...}: {
    imports = [
      m.nixos.profile-oci-micro
      m.nixos.vanguard-hardware
      m.nixos.vanguard-networking
      # Role modules (docs/proposals/2026-07-10-vanguard-second-oracle-node.md).
      # ALL opt-in/disabled by default — importing only registers the options,
      # nothing activates until a role's own `enable` is flipped on. Enable in
      # phases per the proposal (R1+R2 first, R3 next, R4 last and only after
      # its extra prerequisites are met).
      m.nixos.fleet-dns # R1
      m.nixos.dead-mans-switch # R2
      m.nixos.vault-witness # R4 — see the heavy warning in that file
    ];

    # Rollback guard: a public-facing host must keep SSH + Tailscale up.
    system.stateVersion = "25.11";

    # Phase 1 roles (docs/proposals/2026-07-10-vanguard-second-oracle-node.md
    # §enablement): the light pair — R1 CoreDNS secondary resolver (tailnet
    # fallback, tens of MB, bound to tailscale0) + R2 offsite dead-man's-switch
    # prober (a plain systemd timer). Both cheap on the 1 GB box; R3/R4 stay off
    # until later phases.
    services.fleetDns = {
      enable = true;
      # tailscale0 can have only a link-local IPv6 address when CoreDNS starts.
      listenAddress = config.flake.fleet.hosts.vanguard.tailscaleIp;
      records = {
        "grafana.homelab.pastelariadev.com" = "192.168.10.250";
        "prometheus.homelab.pastelariadev.com" = "192.168.10.250";
      };
    };
    services.deadMansSwitch.enable = true;
    # Probe the public HA endpoint; the internal ingress apex has no certificate.
    services.deadMansSwitch.checkUrl = "https://${config.flake.fleet.services.ha.fqdn}";

    # EFI boot: keep profile-oci-guest's removable-fallback path
    # (efiInstallAsRemovable=true / canTouchEfiVariables=false), the
    # voyager-proven route. A declarative NVRAM entry does NOT survive Oracle's
    # stop/start (OCI drops EFI vars — see the profile comment), so the fix for
    # Ubuntu's leftover entry winning is imperative and lives in the infect step:
    # `just infect-vanguard` deletes Ubuntu's `ubuntu` NVRAM entry + its
    # `/boot/efi/EFI/ubuntu` dir during the noreboot window so firmware falls
    # back to NixOS's removable BOOT<arch>.EFI. Nothing host-specific to override
    # here.

    # DIAGNOSTIC (2026-07-11): make GRUB itself emit to the Oracle serial console
    # (ttyS0). NixOS GRUB defaults to gfxterm on the VGA tty0, so a GRUB-level
    # hang/rescue is invisible on the OCI serial console (which only shows the
    # firmware POST, then goes dark the instant GRUB takes over — exactly what we
    # observed). The kernel already logs to ttyS0 via profile-oci-guest's
    # console=; this extends that to the bootloader so we can watch the menu and
    # any error. Harmless if it boots fine.
    boot.loader.grub.extraConfig = ''
      serial --unit=0 --speed=115200 --word=8 --parity=no --stop=1
      terminal_input console serial
      terminal_output console serial
    '';
  };
}
