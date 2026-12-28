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
