# Orion inference cutover

Stage only the six selected files. Check existing copies before reuse, never
overwrite a different file. Keep Kepler serving until Discovery passes all
six routes. Run from the repository root with the fleet SSH identity.

```bash
set -euo pipefail
k=erik@192.168.10.230
o=erik@192.168.10.220
for f in whisper-ggml/ggml-large-v3-turbo.bin parakeet-cpp/tdt-0.6b-v3-f16.gguf ha-agent/ha_agent_tool.gbnf ha-agent/qwen4b-v8-onpolicy-dpo-v9.q5_k_m.gguf embeddings-gguf/bge-m3-q8_0.gguf embeddings-gguf/bge-reranker-v2-m3-Q8_0.gguf; do
  hash=$(ssh -p 2222 "$k" "cd /fast/ai-models && sha256sum $f")
  if ssh -p 2222 "$o" "cd /opt/models && test ! -e $f"; then
    ssh -p 2222 "$k" "cd /fast/ai-models && tar cf - $f" | ssh -p 2222 "$o" 'cd /opt/models && tar xkf -'
  fi
  echo "$hash" | ssh -p 2222 "$o" 'cd /opt/models && sha256sum -c -'
done
```

Orion uses an exact revision pin. Check for local changes and collisions,
then run `just pin-servarr orion <merged-servarr-sha>` for servarr PR 419.
Run `just deploy-preview orion 192.168.10.220` and review the diff before
`just deploy orion 192.168.10.220`. If needed use `just kick-stack orion`
with each of `qwen4b-gpu` and `retrieval-vulkan`.

Verify 1024-dimensional embeddings, reranking, constrained chat, both
transcription routes and the typed HA decision from Discovery. Retire the
old Orion aliases before reusing port 11560. Confirm the same probes
through LiteLLM before deploying Kepler. Keep the old Kepler Compose
checkout pinned until its units stop. On failure restore the old LiteLLM
routes, host generations and Orion pin ffccc1d996dd59a039d4f333bcb68b1546a6f797.

## Evidence

Six file checksums matched, with both ASR files reused. Five focused
placement checks failed before the move. The host suite passed 16 tests
and 13 subtests after it. Orion dry activation added the three units
and would restart Home Manager. These checks do not prove live inference.

The router starts through tailscaled at boot. During initial activation,
after both Compose stacks answer, start the router once without restarting
the tailnet.

```sh
ssh -p 2222 erik@192.168.10.220 'sudo -n systemctl start pqnld-router.service'
```

After checking the production refresh and all gateway probes, stop the
old user units while their pinned YAML still exists, then switch Kepler.

```sh
ssh -p 2222 erik@192.168.10.230 'systemctl --user stop podman-compose-qwen4b-gpu.service podman-compose-retrieval-vulkan.service'
just deploy kepler 192.168.10.230
```

The dry activation listed three custom secret symlinks for removal.
The active and target manifests matched on name, key, path, owner and
mode. Verify the links resolve after activation.

During Home Manager activation the old units may briefly restart before
their definitions disappear. Repeat the stop above after switching. If
the qwen4b-gpu container remains, verify its Compose project label before
stopping it. Leave the weights and stopped containers intact.

```sh
ssh -p 2222 erik@192.168.10.230 'test "$(podman inspect -f "{{index .Config.Labels \"com.docker.compose.project\"}}" ha-agent-qwen4b)" = qwen4b-gpu && podman stop ha-agent-qwen4b'
```

## Cutover result

Orion is pinned to servarr 15f2deba5a8553cfba767b2557e66cfb7842c804.
All three custom Kepler secret links resolved after activation. Kepler
had no listener on the six ports after the final stop. Discovery gateway
probes then returned 32 vectors of dimension 1024, correct document order,
HassGetCurrentTime for the synthetic time prompt and a typed HA choice.
Both ASR routes transcribed the Portuguese sentence. A bare light command
without a tool prompt produced repeated calls in the 4B output. No tools
were executed. Do not treat the synthetic probe as an HA quality benchmark.
