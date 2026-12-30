"""Create one mobile token in Discovery OpenBao. Never rotate or print credentials."""
import ipaddress
import json
import os
import re
import stat
import subprocess
import sys

FIELD = "ROMOZINHA_CONDUIT_TOKEN"
URL = "http://127.0.0.1:8200/v1/secret/data/home/romozinha-conduit"


def read_handoff(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid() or info.st_size > 4096):
            raise ValueError
        pairs = json.load(stream, object_pairs_hook=list)
    if len(pairs) != 1 or not isinstance(pairs[0], tuple) or pairs[0][0] != FIELD:
        raise ValueError
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", pairs[0][1]):
        raise ValueError
    return dict(pairs)


def seed(path):
    expected = read_handoff(path)
    with open("fleet.json") as fleet:
        host = ipaddress.ip_address(json.load(fleet)["hosts"]["discovery"]["ip"])
    operator = subprocess.check_output(
        ["sops", "--decrypt", "--extract", '["vault_root_token"]', "secrets/sops/secrets.yaml"],
        stderr=subprocess.DEVNULL, text=True).strip()
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", operator):
        raise ValueError

    def request(create=False):
        # curl reads its config from stdin so neither credential appears in argv.
        config = f'header = "X-Vault-Token: {operator}"\n'
        if create:
            body = json.dumps({"options": {"cas": 0}, "data": expected})
            config += 'header = "Content-Type: application/json"\n'
            config += f'data-binary = {json.dumps(body)}\n'
        response = subprocess.check_output(
            ["ssh", "-T", "-o", "BatchMode=yes", "-p", "2222", f"erik@{host}",
             f"""curl -q --noproxy '*' --max-time 15 -s -w '\\n%{{http_code}}' --config - {URL}"""],
            input=config, text=True, timeout=30, stderr=subprocess.DEVNULL)
        body, status = response.rstrip().rsplit("\n", 1)
        return status, body

    status, body = request()
    if status == "404":
        if request(create=True)[0] != "200":
            raise ValueError
        status, body = request()
    if status != "200" or json.loads(body)["data"]["data"] != expected:
        raise ValueError


if __name__ == "__main__":
    try:
        seed(sys.argv[1])
    except Exception:
        sys.exit("Conduit seed failed. Check the handoff, operator access and existing KV version.")
    print("Conduit token verified in OpenBao.")
