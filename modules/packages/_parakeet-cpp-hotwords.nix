{
  lib,
  stdenv,
  fetchgit,
  cmake,
  ninja,
  pkg-config,
  shaderc,
  vulkan-loader,
  vulkan-headers,
  gcc,
}:
# Source build of the hotword-biased fork. The previous package installed the
# upstream prebuilt Vulkan release; the fork patch requires compiling ggml and
# the server here.
stdenv.mkDerivation (finalAttrs: {
  pname = "parakeet-cpp";
  version = "0.6.1-hotwords";

  src = fetchgit {
    url = "https://github.com/ErikBPF/parakeet.cpp";
    rev = "afe8038dbf28b0915439d0cf139cc3d274832d73";
    hash = "sha256-KDb0buv131lReP6oVNlkQPrmRmphVdHe9BtXN170+8o=";
    fetchSubmodules = true;
  };

  nativeBuildInputs = [cmake ninja pkg-config shaderc];
  buildInputs = [vulkan-loader vulkan-headers (lib.getLib gcc.cc)];

  cmakeFlags = [
    "-DPARAKEET_BUILD_TESTS=OFF"
    "-DPARAKEET_BUILD_SERVER=ON"
    "-DPARAKEET_BUILD_CLI=ON"
    "-DPARAKEET_WITH_CED=OFF"
    "-DPARAKEET_WITH_VOICEDETECT=OFF"
    "-DPARAKEET_GGML_VULKAN=ON"
    "-DGGML_NATIVE=OFF"
    "-DBUILD_SHARED_LIBS=OFF"
    "-DGGML_SHARED=OFF"
    "-DGGML_BACKEND_SHARED=OFF"
  ];

  installPhase = ''
    runHook preInstall
    install -Dm755 examples/server/parakeet-server $out/bin/parakeet-server
    install -Dm755 examples/cli/parakeet-cli $out/bin/parakeet-cli
    install -Dm644 ${finalAttrs.src}/LICENSE $out/share/licenses/parakeet-cpp/LICENSE
    runHook postInstall
  '';

  meta = {
    description = "Parakeet.cpp ASR server and CLI with TDT hotword bias";
    homepage = "https://github.com/ErikBPF/parakeet.cpp";
    license = lib.licenses.mit;
    mainProgram = "parakeet-server";
    platforms = ["x86_64-linux"];
  };
})
