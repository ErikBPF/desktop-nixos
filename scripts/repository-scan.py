"""Offline, report-only scans of pinned Git objects in a trusted local mirror."""
import argparse
import hashlib
import json
import os
import re
import resource
import runpy
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

integrity = runpy.run_path(str(Path(__file__).resolve().parents[1] / "modules/services/_host-integrity-run.py"))
SENSITIVE = re.compile(rb"secret|credential|sops|vault|openbao|password|token|(?:^|/)\.env|"
                       rb"(?:^|/)(?:\.ssh|\.gnupg|id_rsa|id_ed25519|id_ecdsa|id_dsa|kubeconfig|\.netrc|\.npmrc)|"
                       rb"\.(?:pem|key|pfx|p12|p8|crt|cer|der|csr|jks|kdbx|age|gpg|tfstate.*)$", re.IGNORECASE)
CACHES = {b".git", b".cache", b"node_modules", b"graphify-out", b"worktrees", b".direnv", b".terraform"}
LFS_HEADERS = (
    b"version https://git-lfs.github.com/spec/v1",
    b"version https://hawser.github.com/spec/v1",
    b"version http://git-media.io/v/2",
)


def stage(args, report, directory, deadline):
    def git(*argv, data=None):
        return subprocess.run(
            ["git", "--no-lazy-fetch", "--no-replace-objects", "-c", "core.hooksPath=/dev/null",
             "-C", args.repo, *argv], input=data, check=True, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=deadline - time.monotonic(),
        ).stdout

    if git("rev-parse", "--show-prefix") != b"\n":
        raise ValueError("expected repository root")
    storage = git("rev-parse", "--show-object-format=storage").strip()
    width = {b"sha1": 40, b"sha256": 64}.get(storage)
    if not width:
        raise ValueError("unsupported object format")

    def pinned(oid):
        return len(oid) == width and re.fullmatch("[a-f0-9]+", oid)

    if not pinned(args.revision) or git("cat-file", "-t", args.revision) != b"commit\n":
        raise ValueError("expected pinned commit")
    report["revision"] = args.revision
    excluded = report["excluded"]
    if args.history:
        if git("rev-parse", "--is-shallow-repository").strip() != b"false":
            raise ValueError("incomplete history")
        raw = git("log", "--format=", "--root", "-m", "--raw", "--no-abbrev", "-z",
                  "--no-renames", "--no-ext-diff", "--no-textconv", "--diff-filter=AMT", args.revision, "--")
        fields = iter(raw.split(b"\0")[:-1])
        entries = ((header.split()[1], header.split()[3], name) for header, name in zip(fields, fields, strict=True))
    else:
        changed = None
        if args.base and pinned(args.base):
            try:
                git("merge-base", "--is-ancestor", args.base, args.revision)
            except subprocess.CalledProcessError:
                pass  # Missing or divergent baselines require a full scan.
            else:
                report.update(mode="delta", base=args.base)
                changed = set(git("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
                                  "--no-textconv", args.base, args.revision, "--").split(b"\0"))
        tree = git("ls-tree", "-rz", args.revision).split(b"\0")[:-1]
        entries = ((row[:6], row.partition(b"\t")[0].split()[2], row.partition(b"\t")[2]) for row in tree
                   if changed is None or row.partition(b"\t")[2] in changed)

    objects = {}
    for mode, oid, name in entries:
        if mode not in (b"100644", b"100755"):
            excluded["nonregular"] += 1
        elif SENSITIVE.search(name):
            excluded["sensitive"] += 1
        elif CACHES.intersection(name.lower().split(b"/")):
            excluded["cache"] += 1
        else:
            objects[oid] = None
    if not objects:
        return
    sizes = git("cat-file", "--batch-check=%(objectsize)", data=b"\n".join(objects) + b"\n")
    total = 0
    for oid, size in zip(objects, sizes.splitlines(), strict=True):
        size = int(size)
        if size > 32 << 20 or total + size > 256 << 20 or report["staged"] >= 20000:
            excluded["limit"] += 1
            continue
        blob = git("cat-file", "blob", oid)
        total += size
        if blob.startswith(LFS_HEADERS):
            excluded["lfs"] += 1
            continue
        if not blob:
            excluded["empty"] += 1
            continue
        (directory / str(report["staged"])).write_bytes(blob)
        report["staged"] += 1


# Servarr f4fc4f7, Cosmo 1.1 through 1.5. Each pair of hits consists solely
# of NUL-separated PEM parser delimiters. Never ignore a firmware path or rule.
COSMO_LINES = {
    "75c1bf1ec81a78a9d06e94bd083a081cfa5e3927f7890d9e8da4410eaa998532": 1129,
    "24000aff7b61af827c389e43232e5814b30d053c50e985b118f497b1ddb47d9e": 1128,
    "ca33a7d8f7d0f6735772c10b702d672754cbf95785dbdd5382866c21bdb91bbc": 1128,
    "7ceae5206a6da08509a143290aeef520ea9a2cebbf6458ec06f6ff2262242b6c": 1130,
    "4a582f70a75793b1f72cc48122eccf01adcbe92a5a59522da6da0b0d656f9b8f": 1128,
}


# Review credit applies only to these exact committed bytes and coordinates.
REVIEWED_SPANS = {
    # Podman image reference in the Orion benchmark
    ("servarr", "4e8a02160f38c889e847654f75daf38fc8c9ab43bce5122f17e245d53b0e5a31"): "generic-api-key 6 35 6 70",
    # Discord allowed user IDs
    ("desktop-nixos", "4bd23d11c25a3f1e1b6a8fbbd7991183476b8f6b5613dc1ab57d0eea6324f570"): "discord-client-id 106 10 106 53",
    ("desktop-nixos", "4853918d05cbeffe28d02bbe8d784c82474366c306a57d29f32e6c30a2f7adf9"): "discord-client-id 120 10 120 53",
    ("desktop-nixos", "e79a4d761fce8d39e87d1ba090edd9fbe187d9e3d8b41b0cc7d03c4c4bbdfb06"): "discord-client-id 120 10 120 53",
    ("desktop-nixos", "b5ea5cb9c043c0faf37d5ca5afe93650a56385fcdd0714839bf8214ea39ba915"): "discord-client-id 126 10 126 53",
    # Kepler migration prerequisites in prose
    ("desktop-nixos", "ef799497290401739014dcb288104faec4f9ae8b4f9861816d91724949624ea0"): "generic-api-key 56 45 56 85",
    # Synthetic PEM delimiters around a non-key test string
    ("desktop-nixos", "6b17ae85e0218e1a7dbcf9047e74e6ab31dcef4422098dbe4748d5a04c5fa8fc"): "private-key 399 15 401 39",
    # Provider signing key fingerprint
    ("homelab-iac", "8b398e60a893d03181beb48adfbc0302964a72ca5e2f2a38c7838e15b41ab268"): "generic-api-key 7 5 7 72",
    ("homelab-iac", "79105bf2b9d127ad3c22b298511ce403f2ce054dfb457d54f689749fd3409809"): "generic-api-key 7 5 7 72",
    # Authentik signing key object UUID
    ("homelab-iac", "5be529950c34ad26f330d94eba4dfb12de10ccd17a1435a4f36c06892bbc3888"): "generic-api-key 36 4 36 70",
    # Contract fixture for the same public UUID
    ("homelab-iac", "c899dbf2f599ec136919038bb3bb5e0de8b308ef2aa5b29f824c4e02c523c402"): "generic-api-key 219 43 219 94",
    # Discord allowed user IDs
    ("servarr", "1f89701a5dcf935f8358b702e6c49eda09af4ba58d5737428e6d3f99eae5f494"): "discord-client-id 84 10 84 49",
    # Guide with a placeholder authorization header
    ("servarr", "d3716883db9fc21ab356c3100b7f2a40a1a68d80d5025921c369f57df47932ca"): "curl-auth-header 198 2 203 41",
}


# Earlier blob versions reviewed separately. A return to the current tree
# must still surface in snapshot reports, even for these exact bytes.
HISTORY_SPANS = {
    ("desktop-nixos", "11708ec8f2d118955aac756bf0ab28f755200e4ce3ce34b6197872770b97e41e", "discord-client-id 105 10 105 53"),
    ("desktop-nixos", "6b82bb76432ab2c96a4cfc0a60c2c39ab2f7e9b742ed9db609e58bda89d3990e", "discord-client-id 105 10 105 53"),
    ("desktop-nixos", "887d538cf2f3da199bb8b1489b69a039e543d4ef8a845c7e07008af4c0d4c37e", "discord-client-id 105 10 105 53"),
    ("desktop-nixos", "994ae84aea96fa36b1e1cfad240b629860559ce7d6d058451ad4ca36284cca31", "discord-client-id 105 10 105 53"),
    ("desktop-nixos", "1ce41d44ca9d28dc3698c56878343e3a9f7203152b44e12ac4c8d6b255cc0591", "discord-client-id 106 10 106 53"),
    ("desktop-nixos", "3d03079bc0d5cf82dd7a1783f8100a4f762f0fa876559bf47a1a46c11e320675", "discord-client-id 106 10 106 53"),
    ("desktop-nixos", "402323bba635fd374f90635ac2b6d4492c491be5f85cd6e4b356e1cbb8b018a6", "discord-client-id 106 10 106 53"),
    ("desktop-nixos", "6589e1baaa4e29aae22f0e5c6cc9bf2d85810431f9b2a6bdafa284e085955f13", "discord-client-id 106 10 106 53"),
    ("desktop-nixos", "a3cbac269d5754064480ae79304e41c6c15f15ef36e81bd5dbb8326be30c8850", "discord-client-id 106 10 106 53"),
    ("desktop-nixos", "dee39072f3e40a3a60babca6de2148163518fe958ece8c664b46308e0da72893", "discord-client-id 106 10 106 53"),
    ("desktop-nixos", "e9827ebfab9054b214cab6c18dd99a664a5db925d66091b18d9c78faaf5b0e46", "discord-client-id 106 10 106 53"),
    ("desktop-nixos", "f989c5afd2a33b28e145da8ce46c6ce7ec1fef7732358667f269ad01a2769014", "discord-client-id 106 10 106 53"),
    ("desktop-nixos", "0bb76adb25d3ef2b4ed717601fb0fa3c8de5ead10ee60a083d176f56b4afe59d", "discord-client-id 107 10 107 53"),
    ("desktop-nixos", "99e3b2bb072f30ef10c8838f348419437e6656a83cdceb2b3b821fdbf391e490", "discord-client-id 107 10 107 53"),
    ("desktop-nixos", "79c2a7d52c245186d58c0c4c1eefdae1a5f56e7939e3b8dad49bf73e16a28a55", "discord-client-id 114 10 114 53"),
    ("desktop-nixos", "ed64e82df3ab79e8e580371b603a1dfacc8e3f69195d85295fcb59873fa3e428", "discord-client-id 115 10 115 53"),
    ("desktop-nixos", "a471e075730b0aa012226bcbffe19bd52a2dcdec47d33e9759137dfacaca83a4", "discord-client-id 88 8 88 68"),
    ("desktop-nixos", "a9f6757d97bc7914814ec2d49e5409bdf7132628552f47ff472cc3363393d5a0", "discord-client-id 89 10 89 53"),
    ("desktop-nixos", "c3870ab785b1d31471baa699b89bb22a1debd0f2608030953d4ccae4adad5861", "discord-client-id 94 10 94 53"),
    ("desktop-nixos", "4524b63bf1fb0589ceffe7b49dead41e79a519b95d9b7716ead6193be0ef2ddd", "discord-client-id 99 10 99 53"),
    ("desktop-nixos", "65d898e33be8fd4d9c03265ca854eb0451a6d2ad5aff8811e68c89cc10d0d1bc", "generic-api-key 13 2 13 76"),
    ("desktop-nixos", "da655c0648fbb33355f61d4d68d39b34db0e04d5977c38a6d68bc05cd7e85326", "generic-api-key 13 2 13 76"),
    ("desktop-nixos", "882320e812fdf07856b7781bb04ce9fb7f384d571870efd6e8bf6b041c789dfd", "generic-api-key 15 10 15 55"),
    ("desktop-nixos", "d1dd6976773b275e0c7ca58e49a7c66390fac8ba4083be9145273c1f53de7eea", "generic-api-key 15 10 15 55"),
    ("desktop-nixos", "774d2028f04351db0af030a108e866fbf3d06d49607105a97f8e3e1f60b553b9", "generic-api-key 18 10 18 55"),
    ("desktop-nixos", "1d3ea83cdba75e9d5e7d5a296d5f5e4f2a23eb30172af849714f7b7e8e4db68c", "generic-api-key 52 45 52 85"),
    ("desktop-nixos", "f1af9523ca06763040bbbba8cc124309c32f7a6ec0995f8d566ef1f871f306d9", "generic-api-key 52 45 52 85"),
    ("desktop-nixos", "4b8aeceb248e70a145d705205b0d8a2bdfb960e9966216501e6d5928a7f1932f", "generic-api-key 55 45 55 85"),
    ("desktop-nixos", "fb1f73f7abc11aa747955684112016ff49b134dced07faead5ffbc1a2545d41f", "generic-api-key 55 45 55 85"),
    ("desktop-nixos", "27c95569aaa8f0019d48f65e519c90677e318bcc50e6b894d9eed98d0816334b", "generic-api-key 56 45 56 85"),
    ("desktop-nixos", "3973e01fc936e2867b4dc8c0b87c00cac67784d83d7b4081c8a5b5bc7074d792", "generic-api-key 56 45 56 85"),
    ("desktop-nixos", "a54e05612fb10ce6f134c2bb50d53b885ae9e2405d5e8a7edd133c13d449e339", "generic-api-key 56 45 56 85"),
    ("desktop-nixos", "f5e2edcae9c72147b7bb9552e6651a16a73dd67e5c9c7dfa47d0299098033e9c", "generic-api-key 585 11 585 77"),
    ("desktop-nixos", "c54c0ea1600ed53e963db4e0dc51e2ae800527127f59f54c38a99871421c3f62", "private-key 326 15 328 39"),
    ("desktop-nixos", "2245d933de35707e10e1ff12d5b720e8111c373b8c063fef2dcdce9458c41197", "private-key 328 15 330 39"),
    ("desktop-nixos", "6f3710ffb52cc84e2d610630dc4336d3a1b487ac75d377e10e965a211acb1227", "private-key 345 15 347 39"),
    ("desktop-nixos", "d17f9a1a385c92269226191ece44b71c13855bca1ab348c5a76443b22bd29eab", "private-key 345 15 347 39"),
    ("desktop-nixos", "e85cc129839144d6020aff66a1033b85080f3de5fa84f46b52a24102c8dc4a70", "private-key 345 15 347 39"),
    ("desktop-nixos", "1964f34dfd7078afdc14e4c049df62aef3229e5a370f3a210933b8a06dec498b", "private-key 351 15 353 39"),
    ("desktop-nixos", "3b2d624f66e25d8ee1639c11e31703d51663c8c7d0137b1b1654c7ae1de1d6a8", "private-key 351 15 353 39"),
    ("desktop-nixos", "aa7c4f4eac185477d8cca4e2a3a0ed405a32a20297926ca19f0622094d672eae", "private-key 351 15 353 39"),
    ("desktop-nixos", "e9b9e8adf1f8bbc895edd27fa8cdae6cee2f54851dc014ffaeaea9b8b62f99f0", "private-key 351 15 353 39"),
    ("desktop-nixos", "347711fdb143d34ff1ccbe34cf1afe463f8b6d6228967e82e241370ba01610ec", "private-key 386 15 388 39"),
    ("desktop-nixos", "5be860d829188cfaabeb04abd26a21cbd2bd4390c3ec92334e6803436a7483fc", "private-key 387 15 389 39"),
    ("desktop-nixos", "c4622def4f34a550854465550071c768a91b5bce7bf992a8cbecd5b5ef38b4a8", "private-key 387 15 389 39"),
    ("desktop-nixos", "bf6eb249388c95425abc9c3df50097fb4491493617a2ccab45aa12b6d1777ced", "private-key 394 15 396 39"),
    ("desktop-nixos", "8a49f9c2c12a07450e07cb57b8821739b6194246fe5fb6a1445777ed13f76edc", "private-key 399 15 401 39"),
    ("desktop-nixos", "c7a375addb1ca5deac99f6c51486b632cb82b2319817d0d5365f71401f290811", "private-key 399 15 401 39"),
    ("homelab-iac", "00f3d0dc1a9cd0f65d4ad9f6343cd3aeb1849ec86f760265f025a6703757cced", "generic-api-key 178 43 178 94"),
    ("homelab-iac", "5d4a31f2d72354df8606a7c2d7eb9175813069b176ed5e710ec0d6eb871324a8", "generic-api-key 178 43 178 94"),
    ("homelab-iac", "22377da3c1844cc4948278d3fb4278beb7f44fba0444edd6de5f3ad727f4c513", "generic-api-key 7 5 7 72"),
    ("homelab-iac", "2619c7627b9a4a3ed38d804e660aa32eddb8ce8e6323a232d24605efd7a509b3", "generic-api-key 7 5 7 72"),
    ("homelab-iac", "3a363f503b1a22efdcf0e445f939b2b5f51eb7347eff70be95571ac66bb5ed65", "generic-api-key 7 5 7 72"),
    ("servarr", "1842dabdbc25607789b07ed4148d135d1a1d409fbc5af07d92d8513c04e31361", "curl-auth-user 68 29 68 66"),
    ("servarr", "42b52661e2170c3aa01ef50dfceb27941a635aa5c657251c9605305277dee8b5", "curl-auth-user 68 29 68 66"),
    ("servarr", "620d56a8e8e801ed5f8319538323d1cd02810612015eff7e40d14622514ad6df", "curl-auth-user 68 29 68 66"),
    ("servarr", "c979579c7cf687c15f870bc976aec93f1305d7cc034837072f4a241e68c5dd7a", "curl-auth-user 68 29 68 66"),
    ("servarr", "cf9cd082965b5ddfef1c54c3dff7e9321d9b23327a064bb01d7ab9d5fe7c720f", "curl-auth-user 68 29 68 66"),
    ("servarr", "d587b1b8f2f84d2504e31b723db17e60031eab3e35bca7c301e9634e591120fe", "curl-auth-user 68 29 68 66"),
    ("servarr", "120d30f530bf84976efe2ce211291d8bfbbe0be402d86ced982c8ff7e4f2ae5b", "curl-auth-user 69 29 69 66"),
    ("servarr", "d413b83aab3fb9ba38e849ec1acadc1f7f807bba797b5e150f3d12e5edb174ed", "curl-auth-user 69 29 69 66"),
    ("servarr", "21e1fdaa99b7ee01d100f2a3d02639e8051b393db080942642469aa72a0f5400", "curl-auth-user 82 29 82 66"),
    ("servarr", "49d0ce31dd3d0d748f8fb16cf56270d10a68a47938a11183dd73c1a4cf8138d4", "curl-auth-user 82 29 82 66"),
    ("servarr", "5522dd2ee9960fce5717ad751fa7214bbb7e3776f7cea9ec279a66164fc08308", "curl-auth-user 82 29 82 66"),
    ("servarr", "59e1abf55d5a07220e1bbfabe9c6f40f91c70b924f80f94ae90be6f726bf88ce", "curl-auth-user 82 29 82 66"),
    ("servarr", "c811597ebb0533f96df1eb77b2bc04cbaef3082c82a79267b882997acefa7736", "curl-auth-user 82 29 82 66"),
    ("servarr", "d8d2ac7851d89f23a956580a422c3e4cd6ce9ebc7ad2cf97c3113e09117e4236", "curl-auth-user 82 29 82 66"),
    ("servarr", "f552c9545864bdc3e506111f877344acfdc9ece8d7d620368477b88750ce6bf8", "curl-auth-user 82 29 82 66"),
    ("servarr", "1af2f11d8a0b8b5722359d0e74e8e839d64e8c7ea6de33c0e75378cd9b92cc41", "discord-client-id 79 10 79 49"),
    ("servarr", "deef6217833d37e5d014df1d072244a6f7cc6895d1ba5fe732c4aba6bf58cc98", "discord-client-id 79 10 79 49"),
    ("servarr", "034069c4a3defe126535767d558291aa838e2727128fbcf8608dcbc89f1b7bc5", "discord-client-id 87 10 87 49"),
    ("servarr", "2937ff045df44ac745eaf87837643cc48404bf50f655be8ca9aa33fa1c800c73", "discord-client-id 87 10 87 49"),
    ("servarr", "e2c1e9af2feb9be72602c8547c3d05696d9a5fb16064b42e0679ad5350ea3707", "discord-client-id 87 10 87 49"),
    ("servarr", "169cf88b28ac7a1b58448ba5a434a656a1a80541a114aa5cf29437956146d436", "private-key 1129 682 1129 798"),
    ("servarr", "169cf88b28ac7a1b58448ba5a434a656a1a80541a114aa5cf29437956146d436", "private-key 1129 800 1129 900"),
}


def reviewed_match(repository, digest, span):
    if repository == "servarr" and digest in COSMO_LINES:
        line = COSMO_LINES[digest]
        return span in (f"private-key {line} 682 {line} 798", f"private-key {line} 800 {line} 900")
    return REVIEWED_SPANS.get((repository, digest)) == span


def summarize_matches(report, directory, code, output):
    matches = output.splitlines()
    if code != (10 if matches else 0):
        raise ValueError("inconsistent Gitleaks result")
    digests = {}
    unreviewed = []
    for row in matches:
        match = re.fullmatch(r"/snapshot/([0-9]+) ([^ ]+ [0-9]+ [0-9]+ [0-9]+ [0-9]+)", row)
        if not match or int(match[1]) >= report["staged"]:
            raise ValueError("invalid Gitleaks metadata")
        index, span = match.groups()
        if index not in digests:
            digests[index] = hashlib.sha256((directory / index).read_bytes()).hexdigest()
        key = (report["repository"], digests[index], span)
        if report.get("mode") == "history" and key in HISTORY_SPANS:
            continue
        if not reviewed_match(*key):
            unreviewed.append(f"{digests[index]} {span}")
    # One order-independent aggregate for the private receipt. No matched text.
    identity = hashlib.sha256("\n".join(sorted(unreviewed)).encode()).hexdigest()
    report.update(scanned=None, matches=len(matches), reviewed=len(matches) - len(unreviewed),
                  findings=int(bool(unreviewed)), unreviewed_set=identity)


def scan(args, report, directory, deadline):
    cmd = ["bwrap", "--die-with-parent", "--unshare-all", "--ro-bind", "/nix/store", "/nix/store",
           "--dev", "/dev", "--proc", "/proc", "--size", str(512 << 20), "--tmpfs", "/tmp",
           "--ro-bind", str(directory), "/snapshot", "--clearenv", "--setenv", "HOME", "/tmp"]
    gitleaks = args.history or args.gitleaks
    tool = shutil.which("gitleaks" if gitleaks else "clamscan")
    if not tool:
        raise ValueError("unavailable")
    executable = str(Path(tool).resolve())
    if gitleaks:
        template = Path(__file__).resolve().with_name("gitleaks-metadata.tmpl")
        cmd += ["--ro-bind", str(template), "/template", executable, "dir", "--redact=100",
                "--no-banner", "--exit-code=10", "--log-level=error", "--report-format=template",
                "--report-template=/template", "--report-path=-", "/snapshot"]
    else:
        db = integrity["database"](args.database)
        report["definition_age_seconds"] = int(time.time() - db["published"])
        options = []
        for item in db["selected"].values():
            target = "/db/" + Path(item["path"]).name
            cmd += ["--ro-bind", item["path"], target]
            options.append("--database=" + target)
        cmd += [executable, *options, "--stdout", "--no-summary", "--alert-encrypted=yes",
                "--alert-exceeds-max=yes", "--max-filesize=32M", "--max-scansize=128M",
                "--max-files=1000", "--max-recursion=12", "--max-scantime=0", "/snapshot"]
    if not report["staged"]:
        return
    code, output = integrity["command"](cmd, deadline, {"outputMaxBytes": 4 << 20})
    if gitleaks:
        summarize_matches(report, directory, code, output)
        return
    seen = set()
    for line in output.splitlines():
        match = re.fullmatch(r"/snapshot/(\d+): (OK|.+ FOUND)", line)
        if not match or int(match[1]) >= report["staged"] or match[1] in seen:
            report["excluded"]["unverified"] += 1
            continue
        seen.add(match[1])
        if match[2].startswith(("Heuristics.Limits.", "Heuristics.Encrypted.")):
            report["excluded"]["limit"] += 1
        else:
            report["scanned"] += 1
            report["findings"] += int(match[2] != "OK")
    if code not in (0, 1) or (code == 1 and not report["findings"] and not report["excluded"]["limit"]):
        raise ValueError("scan failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=["desktop-nixos", "servarr", "homelab-iac", "homelab-gitops"])
    parser.add_argument("repo", type=Path)
    parser.add_argument("revision")
    parser.add_argument("--database", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--base")
    mode.add_argument("--history", action="store_true")
    mode.add_argument("--gitleaks", action="store_true")
    args = parser.parse_args()
    if not (args.history or args.gitleaks or args.database):
        parser.error("--database required for ClamAV")
    start = time.monotonic()
    report = {"repository": args.name, "mode": "history" if args.history else "gitleaks" if args.gitleaks else "full", "revision": None,
                  "definition_age_seconds": None, "staged": 0, "scanned": 0, "findings": 0, "excluded": Counter(),
                  "outcome": "error", "last_complete": None}
    try:
        path = os.environ["PATH"]
        os.environ.clear()
        os.environ.update(PATH=path, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                          GIT_ALLOW_PROTOCOL="", LC_ALL="C")
        with tempfile.TemporaryDirectory() as directory:
            stage(args, report, Path(directory), start + 600)
            scan(args, report, Path(directory), start + 600)
        partial = (report["staged"] != report["scanned"] or (report["definition_age_seconds"] or 0) > 345600
                   or any(report["excluded"][key] for key in ("lfs", "limit", "unverified")))
        if not report["staged"] and report["mode"] == "delta" and not report["excluded"] and not partial:
            report["outcome"] = "unchanged"
        elif partial or not report["staged"]:
            report["outcome"] = "partial"
        else:
            report.update(outcome="findings" if report["findings"] else "clean", last_complete=int(time.time()))
    except (OSError, ValueError, RuntimeError, MemoryError, subprocess.SubprocessError):
        pass
    report["duration_seconds"] = round(time.monotonic() - start, 3)
    print(json.dumps(report))


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    main()
