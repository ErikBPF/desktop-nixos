_: {
  flake.modules.nixos.dev-dotnet = {pkgs, ...}: {
    environment.systemPackages = with pkgs; [
      dotnet-sdk_10
      dotnet-runtime_10
      dotnet-aspnetcore_10
      dotnet-ef
      dotnet-outdated
      nuget
      csharp-ls
    ];

    environment.sessionVariables = {
      DOTNET_ROOT = "${pkgs.dotnet-sdk_10}";
      DOTNET_CLI_TELEMETRY_OPTOUT = "1";
    };
  };
}
