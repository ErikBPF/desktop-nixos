# Apollo Qwen4 looped adapter trial

**Status:** Completed offline comparison. Production keeps compact Qwen4 with looping disabled.

Use only during an approved Apollo inference maintenance window. Ordinary
chat, HA and dictation will return 503 until production resumes. Keep
the boot generation, HA routes, firewall and production files unchanged.

Build the patched v0.11.0 source from [Apollo GPU preparation](apollo-gpu-preparation.md)
with [Basalt PR 2534](https://github.com/jesdga95/basalt/pull/2534) at
`dd42ef1c93f9fd8541190d254ef505e24ffdc68d` ported on top. Preserve the
window weight and the layer visit weight, the larger GDN commit bound
and the v0.11.0 verifier types. Regenerate flags. Build the CUDA release
for qwen4exp and run the loop schedule, checkpoint and session CPU tests.
Use the matching v1_step40 Alesha v3 checkpoint from
[Looped Qwen4](https://huggingface.co/sliderforthewin/Looped-Qwen4-35B-A3B/tree/1574631bdf25566d969a65292cc41234da4228c8/v1_step40).
The tensor SHA256 starts with `cd1328a223cf`. The current top-level tensor
is different.

## Operator procedure

1. Assemble `trial/` locally with the release binary, engine loader,
   server files, adapter, and two profiles derived from the running
   profile. Use port 18651 on loopback. Change only the adapter, pass
   count (one or two) and port. Reuse the pinned model and libraries.
   Include a SHA256 manifest. Transfer once to a new private directory.

   ```bash
   tar -C trial -cf - . | ssh apollo 'set -eu; umask 077; cd /var/lib/basalt; mkdir trial-2534-dd42ef1; cd trial-2534-dd42ef1; tar -xf -; sha256sum -c --quiet SHA256SUMS; ./engine --list-flags | grep loop'
   ```

2. Check that the production endpoint is loaded, awake and idle. Schedule
   a transient systemd recovery timer to stop `apollo-loop-trial.service`
   and POST an empty JSON object to `http://127.0.0.1:18641/wake` after
   25 minutes. POST `{}` to `/sleep` on that same port. Proceed only
   on HTTP 200 with status `asleep`. If driver suspend is unsupported,
   use the documented Basalt `/pause` with unload enabled only when idle.
   Require status `paused` and unload `unloaded` before starting.
3. For each pass count run the staged server with `sudo systemd-run`
   under the transient unit above as erik with the production Python
   environment, compact instruction and visible devices. Use private
   temporary storage, a read-only system and no new privileges. Confirm
   two 262144-token slots and the requested pass count. Run the identical
   workload through a loopback SSH tunnel. Stop the trial unit before
   switching pass count. Keep the external hold throughout.
4. On success or failure stop the trial, then POST `{}` to `/wake`.
   Check a real completion, both slots, the normal PQNLD classification
   and the production service. Cancel the timer once restored. If wake
   fails with the cards free, restart the pinned `apollo-qwen4` unit
   and verify both services again. No production model switch is needed.

## Paired benchmark on 2026-12-28

Keep compact production on the two 150 W RTX 5060 Ti cards. The two-pass
build repeated layers 12 through 27. It took 48% longer than production
for two additional passes on HumanEval tasks 75 and 93. The one-pass
control also solved both. Against that control, two passes gained four
cases and lost two. A single run cannot establish a reliable quality gain.

| Workload | Production | Port, one pass | Port, two passes |
| --- | ---: | ---: | ---: |
| GSM8K | 59/60 | 58/60 | 59/60 |
| MATH-500 subset | 32/32 | 32/32 | 32/32 |
| HumanEval | 150/164 | 151/164 | 152/164 |
| HA tool calls | 16/16 | 16/16 | 16/16 |
| Portuguese dictation | 12/12 | 12/12 | 12/12 |
| Total | 269/284 | 269/284 | 271/284 |
| Sum of request times | 187.95 s | 186.43 s | 279.01 s |
| Completion tokens | 45,347 | 45,338 | 50,711 |
| Completion tokens per second including prefill | 241.3 | 243.2 | 181.8 |
| Median server decode tokens per second | 374.9 | 375.7 | 265.8 |

All three runs used Qwen4-35B-A3B NVFP4, INT8 KV, DFlash2 with eight
draft tokens, compact instructions and temperature zero. Requests ran
sequentially in the same order. No generation hit its length cap. The
port disables prompt splitting even for one pass. Two passes also disable
GDN head splitting. Expert cache placement varied. One pass traded four
wins for four losses against production despite equal totals.

Seed 2534 selected [GSM8K](https://github.com/openai/grade-school-math)
and level 4–5 [MATH-500](https://huggingface.co/datasets/HuggingFaceH4/MATH-500)
problems with nonnegative integer answers and no Asymptote diagrams in
five subjects. Math used low reasoning effort and required a final
`####` integer. Other tasks disabled reasoning. All 164
[HumanEval](https://github.com/openai/human-eval) tasks used one generation
and the official checks in isolated, offline Python 3.13 containers.
All canonical solutions passed the grader. Synthetic HA cases required
one exact tool call and room argument. Dictation checks searched for
the corrected deadline and preserved prohibition. These checks cover
the model interface only. They do not measure voice recognition or
actuate devices.

### Concurrent retrieval

Each pair requested three values near the start, middle and end of
repetitive text. Times show the slower request. The production pair
ran after restoring the service. All builds returned the correct values
in order. Two passes added unwanted label names to both 8K responses,
giving four exact replies out of six versus six for both other builds.

| Prompt tokens | Production | One pass | Two passes |
| --- | ---: | ---: | ---: |
| 8,143 each | 4.89 s | 4.84 s | 6.98 s |
| 64,143 and 64,144 | 12.39 s | 16.40 s | 24.36 s |
| 262,043 and 262,044 | 41.23 s | 65.27 s | 140.74 s |

Both trial profiles passed token scoring and prompt echo checks. After
wake, production answered chat, granted both full slots and classified
the lamp correctly through PQNLD. The transient unit and timer stopped.
The staged files remain in the private directory for repeat trials.

Local receipts in the task worktree's Git directory under
`looped-2534/` include the full patch, trial files, pinned inputs,
grader, paired results and instructions. Run `python3 compare.py baseline one two`
and `python3 retr-report.py` there. The full patch applied to Basalt
`14a54d72362ff3c92d15acc19fd3054cf20bc3b6` reproduces source tree
`be6b2c3d8bf9d3f3d6957e7cd71a2f35e3fe0846`.

### Home Assistant replay

The frozen v2 suite in ha-harness at `7bcf6594f1cba8d9fae356f8a78c473ab44b9621`
exercised PQNLD 0.4.0 on Apollo. Run `scripts/eval_decision_endpoint.py`
with two workers and the same Qwen4 descriptor on both endpoints.
All 116 cases completed on both. The offline Rust gate evaluated the
structured predictions serialized with the harness's Qwen tool renderer.
No executor or live audio was connected.

| Measure | Production | Two passes |
| --- | ---: | ---: |
| Correct route | 103/116 | 104/116 |
| Correct HA tool | 42/62 | 42/62 |
| Exact HA calls | 19/62 | 19/62 |
| HA proposals on no-op cases | 2/38 | 2/38 |
| Mismatched HA calls marked for automatic execution | 14 | 16 |
| Elapsed time | 311.74 s | 428.87 s |

Two passes gained two exact calls and lost two. Both builds required
confirmation for one false HA proposal and rejected the other. A mismatch
means the normalized call differed from the frozen reference. The evaluator
substitutes the utterance for free-form arguments. The small synthetic
tool check above covers a narrower task. Keep looping disabled.
