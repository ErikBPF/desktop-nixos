import subprocess
from pathlib import Path

MODULE = Path(__file__).parents[2] / "modules/server/orchestration.nix"


def test_only_network_git_retries_dns_failures(tmp_path):
    source = MODULE.read_text()
    assert "network_git clone " in source
    assert 'network_git -C "$REPO" fetch --prune origin "$BRANCH"' in source
    pinned = source.split('if [ -e "$REPO/.deploy-commit" ]; then')[1].split(
        "EXACT_PIN_ACTIVE=1"
    )[0]
    assert "network_git" not in pinned

    start = source.index("network_git() {")
    function = source[start : source.index("# Target branch:", start)]
    function = function.replace("${pkgs.git}/bin/git", "git").replace(
        "${pkgs.coreutils}/bin/sleep", "sleep"
    )
    fixture = """
        sleep() { :; }
        git() {
            echo called >> "$calls"
            if [[ $(wc -l < "$calls") -le $1 ]]; then
                echo "$2" >&2
                return 128
            fi
        }
    """
    for failures, message, code, attempts in [
        (2, "Could not resolve hostname github.com", 0, 3),
        (99, "Could not resolve hostname github.com", 128, 6),
        (1, "Permission denied", 128, 1),
    ]:
        calls = tmp_path / str(attempts)
        result = subprocess.run(
            [
                "bash",
                "-euc",
                fixture + function + '\ncalls=$1; network_git "$2" "$3"',
                "_",
                calls,
                str(failures),
                message,
            ],
        )
        assert result.returncode == code
        assert len(calls.read_text().splitlines()) == attempts
