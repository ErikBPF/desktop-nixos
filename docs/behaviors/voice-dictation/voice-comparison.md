# Short dictation comparison on 2026-12-20

> test if we would have any benefit of tools like whisper flow and whisperx

Keep raw dictation as the default. Offer cleanup on demand, with a way to
recover the original words. Test 10–20 real microphone captures with consent
before changing glossary defaults. Reserve [WhisperX](https://github.com/m-bain/whisperX)
for a separate evaluation if speaker labels or word timestamps become useful.

## Evidence

[Per-clip results](voice-comparison.csv) include each reference, transcript,
elapsed seconds and raw word errors. Eight eSpeak NG clips at 145 words per
minute covered five Brazilian Portuguese and three English requests. Each
method received the same audio. One trial per clip, no microphone, no
third-party transcription. Reference words were case-folded and punctuation
ignored. Word error rate divides total word edits by 72 scripted words.
Synthetic pronunciation can itself obscure names and corrections.

| Method | Word edits | Median seconds |
| --- | ---: | ---: |
| Endeavour through LiteLLM, whisper-pt-br | 13 | 0.56 |
| Same with the installed glossary | 17 | 0.58 |
| Same with seven expected technical terms | 15 | 0.61 |
| WhisperX 3.8.6 on Kepler | 18 | 34.79 |

Gateway timing covers the request and response. Default and installed glossary
alternated order. A separate prompt listed Spark Connect, Azure CLI, Kubernetes,
Grafana, Redis, Terraform and Airflow. It recovered Grafana but missed Redis.
The glossary was deliberately given the expected terms, an advantage in this trial.

WhisperX used mobiuslabsgmbh/faster-whisper-large-v3-turbo at 0a363e91,
int8, four CPU threads, batch one, Pyannote voice activity detection and
automatic language detection. Timings include file decode and transcription
after model load. Kepler was busy. This comparison measures two setups.
It cannot isolate engine speed or predict Apollo GPU latency. Word alignment
and speaker labels were outside the short single-speaker test.

## Editing experiment

[Wispr Flow](https://wisprflow.ai/post/flow-on-linux) itself was not run.
We tested analogous cleanup with a separate prompt on Apollo Qwen4 via
SSH and its loopback API, without clipboard context. Median added time was
0.34 seconds. The model removed “um” and kept “tomorrow” and “without
changing the code” in the English correction. Whisper lost the corrected
Portuguese appointment time, and editing kept the wrong day. It also turned
a request about Spark Connect into a generic phrase about a connection.
These outputs show why a raw copy matters. No live configuration changed.
