{pkgs}: let
  # Exact wheel URLs and hashes keep new index releases out of builds.
  # Refresh explicitly with `just update-graphify <version>`.
  graphifyLock = builtins.fromJSON (builtins.readFile ./graphify-lock.json);
  graphifyWheels = pkgs.linkFarm "graphify-wheels-${graphifyLock.version}" (map (wheel: {
      name = wheel.filename;
      path = pkgs.fetchurl {inherit (wheel) url sha256;};
    })
    graphifyLock.wheels);

  graphify = assert pkgs.lib.assertMsg (pkgs.python3.pythonVersion == graphifyLock.pythonVersion)
  "Refresh the Graphify wheel lock before changing its Python version";
    pkgs.stdenvNoCC.mkDerivation (finalAttrs: {
      pname = "graphify";
      inherit (graphifyLock) version;

      nativeBuildInputs = [pkgs.uv pkgs.autoPatchelfHook];
      buildInputs = [pkgs.stdenv.cc.cc.lib pkgs.zlib];

      buildPhase = ''
        runHook preBuild
        export HOME="$TMPDIR"
        export UV_CACHE_DIR="$TMPDIR/uv-cache"
        ${pkgs.uv}/bin/uv venv --python ${pkgs.python3}/bin/python --no-seed "$out"
        ${pkgs.uv}/bin/uv pip install --python "$out/bin/python" --no-index \
          --find-links ${graphifyWheels} 'graphifyy[mcp]==${finalAttrs.version}'
        runHook postBuild
      '';

      dontUnpack = true;
      installPhase = "true";
      doInstallCheck = true;
      installCheckPhase = ''
        runHook preInstallCheck
        ${pkgs.python3}/bin/python ${../../tests/graphify-lock/runtime.py} "$out"
        runHook postInstallCheck
      '';

      meta = {
        description = "Knowledge graph builder and MCP server for repositories";
        homepage = "https://pypi.org/project/graphifyy/";
        license = pkgs.lib.licenses.mit;
        mainProgram = "graphify";
        platforms = ["x86_64-linux"];
      };
    });

  # donsetch ships a prebuilt linux-x64 tarball (binary + libonnxruntime.so).
  # The binary dlopens libonnxruntime.so by name, so the install layout must
  # put the .so beside it and append $ORIGIN to the rpath. Refresh url/hash with
  #   nix store prefetch-file --json --hash-type sha256 <url>
  donsetchLock = {
    version = "4.7.4";
    url = "https://github.com/dondai44423/donsetch/releases/download/v4.7.4/donsetch-linux-x64.tar.gz";
    sha256 = "sha256-oe0cccYnYsfpr6b7d8xFFIUDCSZQR/9f9NIZU6XZo4E=";
  };
  donsetch = pkgs.stdenvNoCC.mkDerivation {
    pname = "donsetch";
    inherit (donsetchLock) version;
    src = pkgs.fetchurl {inherit (donsetchLock) url sha256;};
    nativeBuildInputs = [pkgs.autoPatchelfHook];
    buildInputs = [pkgs.stdenv.cc.cc.lib];
    sourceRoot = ".";
    dontConfigure = true;
    dontBuild = true;
    # autoPatchelfHook only adds rpath entries for NEEDED libraries; the
    # dlopen-only libonnxruntime.so is found via this $ORIGIN entry.
    appendRunpaths = ["$ORIGIN"];
    installPhase = ''
      runHook preInstall
      install -Dm755 donsetch "$out/bin/donsetch"
      install -Dm644 libonnxruntime.so "$out/bin/libonnxruntime.so"
      runHook postInstall
    '';
    meta = {
      description = "Search and fetch MCP server (prebuilt release binary)";
      homepage = "https://github.com/dondai44423/donsetch";
      mainProgram = "donsetch";
      platforms = ["x86_64-linux"];
    };
  };
in {inherit graphify donsetch;}
