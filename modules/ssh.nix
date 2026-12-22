_: {
  flake.modules.home.ssh = {
    lib,
    osConfig ? {},
    ...
  }: let
    onEndeavour = (osConfig.networking.hostName or "") == "endeavour";
  in {
    home.file.".ssh/ro_config" = {
      text = ''
                # Fleet aliases resolve through tailnet MagicDNS; sshd listens on 2222.
                Host *
                  ForwardAgent no
                  AddKeysToAgent no
                  Compression no
                  ServerAliveInterval 0
                  ServerAliveCountMax 3
                  HashKnownHosts no
                  UserKnownHostsFile ~/.ssh/known_hosts
                  ControlMaster no
                  ControlPath ~/.ssh/master-%r@%n:%p
                  ControlPersist no
                  SetEnv TERM=xterm-256color

                Host github_erikbpf
                  HostName github.com
                  User git
                  IdentityFile ~/.ssh/id_ed25519

                Host github_nstech
                  HostName github.com
                  User git
                  IdentityFile ~/.ssh/id_rsa

                # NixOS fleet hosts resolve via tailnet MagicDNS (no LAN HostName override).
                # sshd is fleet-wide on port 2222 (modules/networking/openssh.nix).
                Host apollo archinaut challenger discovery endeavour kepler orion pathfinder telstar vanguard voyager 192.168.10.220
                  Port 2222
                  User erik

                # Ubuntu work VM runs behind libvirt NAT on endeavour; its guest WARP
                # firewall accepts only the 192.168.4.0/24 source assigned there.
                Host ubuntu-work
                  HostName 192.168.122.74
                  User erik
                  Port 22
                  ForwardAgent no
                  ${lib.optionalString (!onEndeavour) "ProxyJump endeavour"}

        ${lib.optionalString (!onEndeavour) ''
          Host ubuntu-work-socks
            HostName 192.168.122.74
            User erik
            Port 22
            ForwardAgent no
            ProxyJump endeavour
            DynamicForward 127.0.0.1:1080
            ExitOnForwardFailure yes

        ''}      '';
      onChange = ''
        install -d -m 0700 "$HOME/.ssh"
        config_tmp="$(mktemp ~/.ssh/config.XXXXXX)"
        trap 'rm -f "$config_tmp"' EXIT
        install -m 0400 ~/.ssh/ro_config "$config_tmp"
        mv -f "$config_tmp" ~/.ssh/config
      '';
    };
  };
}
