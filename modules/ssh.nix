_: {
  flake.modules.home.ssh = _: {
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

      '';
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
