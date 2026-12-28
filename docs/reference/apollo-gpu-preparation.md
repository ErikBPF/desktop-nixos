# Apollo: the two RTX 5060 Ti cards

**Status:** Live. The retired RTX 3070 is gone; both Blackwell cards are
installed, capped at 150 W and driven by the open kernel modules.

## Selected behavior

Apollo runs two RTX 5060 Ti cards on the native NVIDIA driver, persistence
service and conservative power service; each present GPU is identified by PCI
model and mutated by UUID. Unknown models, failed inventory and unsupported
power limits fail visibly; a failure on one card does not skip the other.
NVIDIA CDI generation requires successful power-policy application. This does
not police arbitrary host CUDA clients or revoke an already-generated CDI file
if an operator later changes settings.

| Card | PCI device | Power ceiling | Graphics clock policy |
|---|---|---:|---|
| Each RTX 5060 Ti | 2D04 | 150 W (firmware minimum) | Firmware-managed; prior lock reset |

150 W is the lowest ceiling the board firmware accepts, established by live
evidence on 2026-09-08: both boards report a 150–180 W range and the earlier
145 W attempt silently failed, leaving both cards at 180 W. `nvidia-smi`
validates the requested range and warnings are failures. The retired RTX 3070
(`2484`/`2488`) is no longer a known device, so a 3070 present in inventory is
refused rather than capped. Limits apply at boot and when the power service
restarts. Each known card also receives `--reset-gpu-clocks`, removing any
earlier graphics-clock lock.

The 150 W ceiling is a power/clock default, **not a verified voltage undervolt**.
Actual V/F curve tuning requires supported controls and stability qualification
on each physical card. After a driver reset or unload/reload, reapply and verify
the limits before resuming GPU work.

Blackwell requires **open** kernel modules, which this host selects for both
cards. Preserve the exact host kernels, networking, storage and paused household
inference. No workload migration or GPU passthrough is part of this change.

Verification slice: the effective GPU options test (open-only modules, CDI
dependency, clocks service, exact power limits) plus the production power script
run against fake two-card, unknown-card, retired-3070, empty, inventory-failure
and per-device-failure cases. Source tests do not prove the installed cards work.

## Boot staging and rollback

This changes kernel-module flavor: use **boot staging**, no live driver switch
or automatic reboot.

```sh
ssh -p 2222 erik@192.168.10.174 \
  'readlink -f /run/current-system; readlink -f /run/booted-system/kernel
   readlink -f /nix/var/nix/profiles/system
   sudo bootctl list --no-pager'
just dry apollo
just build apollo
just deploy-rs-boot apollo
```

After staging, verify the new default, the accepted generation's actual boot
entry and unchanged running system/kernel. Return retention to the host
baseline only after open-driver and two-card hardware acceptance.

## Apply clock correction without a driver switch

After review, the production helper can apply power limits and reset graphics
clock locks on the running driver, without replacing remote configuration:

```sh
ssh -p 2222 erik@192.168.10.174 'sudo bash -s' < modules/hosts/apollo/_gpu-power.sh
ssh -p 2222 erik@192.168.10.174 \
  'nvidia-smi --query-gpu=uuid,name,power.limit --format=csv; nvidia-smi -q -d CLOCK'
```

Boot-stage the same source through the owner recipe for persistence. The old
running service still contains the historical cap until the prepared generation
boots; restarting that old service can reintroduce it. Reapply this helper if
that happens. No driver reload or reboot is required for the clock reset itself.

## Acceptance

After a planned power-off installation and boot into the prepared generation:

```sh
ssh -p 2222 erik@192.168.10.174 \
  'cat /proc/driver/nvidia/version
   nvidia-smi --query-gpu=uuid,name,pci.bus_id,pci.device_id,memory.total,power.limit,power.min_limit,power.max_limit --format=csv
   systemctl status nvidia-conservative-clocks nvidia-persistenced nvidia-container-toolkit-cdi-generator --no-pager
   nvidia-smi -q -d CLOCK
   systemctl --failed --no-pager'
just diagnose-apollo-worklab
```

Require two 5060 Ti identities, open modules, both applied power ceilings,
default graphics-clock policy, NVIDIA CDI inventory for both cards, automatic
`lan0` networking and NFS. Inventory alone is not compute acceptance. Use the
bounded CUDA correctness procedure in
[GPU exchange](kepler-apollo-gpu-exchange.md), selecting each UUID through
`CUDA_VISIBLE_DEVICES`, then a bounded combined run. Record each result,
temperature and current-boot Xid faults. The configured GPU sum is now 300 W;
that is not PSU sizing — size cabling and the PSU against the actual board
limit, CPU and startup transients (the two cards' stock sum is 360 W).

## AI storage

The two system SSDs mirror the Qwen4 artifacts under `/var/lib/basalt`.
The Samsung data disk was decommissioned. Only the dormant DeepSeek
configuration requires its original filesystem. Starting DeepSeek stops
Qwen4 and cannot restore service without that disk.

## Primary references

- [NVIDIA open-module requirements](https://download.nvidia.com/XFree86/Linux-x86_64/595.71.05/README/kernel_open.html)
- [Native power and clock controls](https://docs.nvidia.com/deploy/nvidia-smi/index.html)
- [RTX 5060 family reference specifications](https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/rtx-5060-family/)
- [CUDA Blackwell compatibility](https://docs.nvidia.com/cuda/blackwell-compatibility-guide/index.html)

## Qwen4 on Basalt at boot

See the [looped adapter benchmark](apollo-loop-trial.md) for the private
trial and the production decision.

Apollo boots Qwen4. The `apollo-qwen4.service` runs the Qwen4
NVFP4 profile on both GPUs with the existing 150 W policy.
Basalt on port 18641 reserves two concurrent slots of 262,144 tokens each.
Each slot shares its limit between input and output.
The PQNLD sidecar on loopback port 18642 reads exact token scores from
that same model. Only Discovery can use the Tailscale proxy on port 18643.
LiteLLM uses `/v1/chat/completions` for tools and text and
`/pqnld/v1/chat/completions` for classification.

Ordinary Qwen4 chat defaults to concise replies, including Home Assistant
and dictation. Explicit task and format requirements still apply. OpenAI
chat requests with log probabilities bypass the style instruction to preserve
PQNLD scoring. Raw completions also bypass the chat template.

### Upgrade to Basalt 0.11.0

The [scoring patch](../../modules/hosts/apollo/basalt-pqnld.patch) ports
ErikBPF/basalt d6daaf6c6, 5f5bf91ef and 6c9e40bab. Stock v0.11.0 lacks
PQNLD's exact token IDs and prompt scoring. Keep the previous directory
for rollback. Fresh hosts need the model and libraries from the bootstrap
instructions below first.

Start in the desktop-nixos root. Build in the CUDA 13.4.3 devel Ubuntu
24.04 image with CMake, Git and Python 3 installed, mounting the cloned
source at /opt/basalt. Check the binary hash against the tested pin in
`modules/hosts/apollo/qwen4.nix` before activation.

```bash
set -euo pipefail
patch=$PWD/modules/hosts/apollo/basalt-pqnld.patch
git clone --depth 1 --branch v0.11.0 https://github.com/jesdga95/basalt.git basalt-0.11.0
cd basalt-0.11.0
test "$(git rev-parse HEAD)" = 14a54d72362ff3c92d15acc19fd3054cf20bc3b6
git apply --index "$patch"
test "$(git write-tree)" = b3f8f9b20723b6f7a11a0de2c1ad2e08c91f036b
# Run these two commands in the builder at /opt/basalt.
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBASALT_MODELS=qwen4exp \
  -DBASALT_PYTHON_ENV=OFF -DBUILD_TESTING=OFF -DBASALT_CUDA_RUNPATH=OFF
cmake --build build --target basalt-bench -j10
# On the operator machine, stage the build and reuse the model via Btrfs.
mkdir -p stage/bin
git archive "$(git write-tree)" serve tools data uv.lock | tar -xf - -C stage
cp bin/basalt stage/bin/
tar -C stage -cf - bin serve tools data uv.lock | ssh apollo '
  set -eu
  umask 077
  cd /var/lib/basalt
  old=qwen4-6c9e40bab
  new=qwen4-0.11.0-compact
  mkdir "$new"
  cp -r --reflink=always "$old/lib" "$old/Qwen4-35B-A3B-NVFP4.basalt" "$new/"
  tar -C "$new" -xf -
'
```

### Bootstrap the previous pinned artifacts


Before deploying the new generation, stage the validated build once as
the operator on Apollo. Reserve 50 GiB free on the system mirror. The directory name identifies the
scoring build. Obtain that exact build from the benchmark owner if the local
trial is absent. The verifier checks the engine, Python sources,
CUDA libraries and Jesdga model against the benchmark digests.

```bash
set -euo pipefail
umask 077
trial="$HOME/basalt-trial-1213"
src="$trial/tune/src/pqnld-6c9e40bab"
dest=/var/lib/basalt/qwen4-6c9e40bab
test "$(findmnt -n -o FSTYPE -T /var/lib)" = btrfs
test "$(df -B1 --output=avail /var/lib | tail -1)" -ge $((50*1024**3))
sudo install -d -m 0700 -o "$USER" -g users /var/lib/basalt
mkdir "$dest"
mkdir "$dest/bin" "$dest/lib"
tar -C "$src" --exclude=__pycache__ -cf - serve tools data uv.lock | tar -C "$dest" -xf -
cp "$src/bin/basalt" "$dest/bin/"
cp "$trial"/cuda/nvidia/cu13/lib/{libcudart,libcublas,libcublasLt}.so.13 "$dest/lib/"
cd "$dest"
model=Qwen4-35B-A3B-NVFP4.basalt
curl -fsSL --retry 3 -C - -o "$model.part" \
  "https://huggingface.co/jesdga/Qwen4-35B-A3B-Basalt/resolve/fde27ca96fb02865c677d689a453ae23e826ddfb/$model"
echo "09bc931b1a7b8e2544fcc2b9d8c567f72e778fd4b4cbad0d7c21f7a74e3d07c0  $model.part" | sha256sum -c -
mv -n "$model.part" "$model"
```

### Activate and verify

Run `just dry apollo` and `just deploy-preview apollo 192.168.10.174`.
Review the activation, then run `just deploy apollo 192.168.10.174`.
On Apollo check `systemctl is-active apollo-qwen4 apollo-pqnld nginx`.
The service checks pinned files and runs a one-token completion before
PQNLD starts. Allow several minutes. Check `curl -fsS 127.0.0.1:18641/v1/models`
for `qwen4` and `curl -fsS 127.0.0.1:18642/v1/capabilities` for exact IDs.

From Discovery send synthetic chat, tool and typed classification requests
through the proxy and then through LiteLLM before changing the HA harness.
Check that another tailnet host receives HTTP 403. To recover, revert the
harness configuration only after testing its previous routes. Leave the
model files in place while repairing the host configuration.

### Basalt upgrade benchmark, 2026-12-28

Apollo kept Qwen4 NVFP4, INT8 KV, DFlash2, two full 262,144-token
slots and two RTX 5060 Ti cards capped at 150 W each. The local chat
endpoint ran at temperature zero with reasoning disabled. Times below
include prompt processing and generation. For pairs, the table shows
the slower request. Each review produced 512 tokens.

| Workload | 0.7.3 + 6c9e40bab | 0.11.0 + scoring patch |
| --- | ---: | ---: |
| One 8,152-token source review | 4.87 s | 4.95 s |
| Two source reviews, 31,652 and 32,137 tokens | 12.07 s | 11.79 s |
| Two source reviews, 250,458 and 249,776 tokens | 45.30 s | 46.72 s |
| Two word retrievals, 262,047 and 262,046 tokens | 43.38 s | 40.77 s |

The reviews used v0.11.0 server source in forward and reverse file order.
Both retrievals returned the correct word before and after the switch.
The median streamed decode rate for three 256-token Python LRU cache
generations fell from 355.44 to 293.41 tokens/s. The first prompt was
cold and the next two reused its prefix. Draft acceptance on these
requests fell from 80–87% to 62–69%.

These are sequential deployment observations, one run per long workload.
Expert placement differed between builds. The measurements do not
establish a general speed change or code quality. PQNLD selected the
same class and the exact token ID order was preserved. Log probabilities
changed, so check calibration before relying on prior score thresholds.
For rollback, deploy the previous 467d658e profile with its retained artifacts.

### Coding prompt follow-up, 2026-12-28

With v0.11.0 and the same 150 W limit per GPU, the original 256-token
LRU prompt repeated at 293.4, 297.8 and 297.5 decode tokens/s. All three
replies stopped at the token limit with identical incomplete code.
That probe measures throughput only.

For a completion check, run three Python tasks sequentially in each of
four rounds (A, B, B, A). Use temperature zero, reasoning off and a
2,048-token cap. Ask for interval merging, a topological sort and lazy
batching, each with tests. B adds this instruction to each request.

> Return one compact Python code block including assert tests. No explanation, docstrings or test framework.

| Six requests per variant | A | B |
| --- | ---: | ---: |
| Total wall time | 27.59 s | 8.18 s |
| Generated tokens | 8,748 | 2,602 |
| Median decode tokens/s | 322.35 | 351.20 |
| Functions passing independent checks | 6 | 6 |

All replies finished naturally. The checks ran the extracted functions
in isolated Python containers and covered input preservation, overlapping
endpoints, cycles, isolated nodes, lazy consumption and invalid sizes.
They did not grade the generated test suites. Most of the time saved
came from shorter answers. The compact format omits explanation and
does not suit every client.

Keep DFlash2 at the eight-token maximum. Across both variants the engine
accepted 684 of 1,099 seventh-position drafts. The installed pack has no
DMTP section. No alternate engine width was timed, so this does not
establish an optimal width.

### Compact chat deployment, 2026-12-28

Apollo sets `BASALT_QWEN4_CHAT_INSTRUCTION` in the Qwen4 unit. It requests
a compact answer without forcing Python, capping the response length or
disabling reasoning. On the same three coding tasks with the original
requests, one live round used 1,553 output tokens in 5.11 seconds. The
three extracted functions passed the independent checks. A general
explanation still used headings despite the preference.

Direct synthetic requests preserved a Portuguese deadline correction
and a prohibition, produced the expected kitchen light tool call and
classified a lamp correctly through PQNLD. No device action was executed.
The scoring template omitted the style instruction. Repeated log
probabilities varied. These probes did not exercise the full voice or
Home Assistant applications.

To disable compact replies, remove the environment setting and redeploy.
The previous `qwen4-0.11.0-pqnld` directory also remains available for
a full rollback to the 3fa0518e profile.
