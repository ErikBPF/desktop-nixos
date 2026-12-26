_: {
  flake.modules.home.kepler-ssh = {lib, ...}: {
    home.file.".ssh/ro_config".text = lib.mkAfter ''
      Host 100.72.85.73
        Port 2222
        User erik
      Match originalhost orion,192.168.10.220,100.72.85.73 user erik
        IdentityFile ~/.ssh/id_ed25519
        IdentitiesOnly yes
    '';
  };
}
