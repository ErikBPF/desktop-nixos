# GPL-3.0-only. Restrict the Android UnifiedPush sender before loading the plugin.
{pkgs}:
pkgs.applyPatches {
  name = "conduit-hermes-push-1.2.3";
  src = pkgs.fetchFromGitHub {
    owner = "cogwheel0";
    repo = "conduit-hermes-push";
    rev = "b29e62d75ce8221d27bce1ef29886811dfcb2d11";
    hash = "sha256-UvoZshitGmjDStQ6dVOfOaUWqSwxn7jhd+SsfLfv2XI=";
  };
  patches = [./conduit-private-ntfy.patch];
}
