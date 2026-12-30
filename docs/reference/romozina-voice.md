# Romozina voice

Discovery candidate. Speech runs locally. Chat uses the configured model.

## Speak to Romozina

After deployment, send a native voice note in a private Discord or Telegram
chat for a spoken reply. Use `/voice off` to stop automatic speech and
`/voice on` to resume replies to voice notes. An uploaded audio file may
be classified differently from a recorded note.
Ordinary text stays text by default. This covers short voice notes. It
does not join channels or listen continuously. The command providers belong
to Romozina's profile, so other supported messaging adapters on that profile
can invoke them too.

Discovery runs Portuguese Whisper base and the Brazilian Portuguese
[Faber voice](https://k2-fsa.github.io/sherpa/onnx/tts/all/Portuguese/vits-piper-pt_BR-faber-medium.html)
through pinned sherpa-onnx command providers. Recognition rejects clips
over 30 seconds to avoid acting on a truncated reminder. Reply files use
Ogg Opus. The mounted speech package is read-only. Hermes checks its
temporary gateway output directory against the write roots. Only
`/tmp/hermes_voice` was added. The synthesizer takes text as a process
argument, visible to processes with access to its command line.

Audio conversion needs no network. The messaging platform still handles
the audio. Transcripts can reach the configured chat model, auxiliary
models, session history and backups. Avoid sensitive voice notes until
those flows have been reviewed. No new audio
archive is required for speech.

Run `pytest -q tests/hermes-voice` and `bash tests/hermes-voice/run.sh`
from the flake root with the pinned image in Podman. The latter builds
the Nix package and uses a disposable network-disabled image with synthetic
speech. It tests Portuguese keywords, MP3, Opus, corrupt media and limits.
The adapters classify native notes and check voice, text and opt-out
behavior.
It does not measure recognition quality in noise or test Discord transport.
After deployment verify the actual note, text, correction and timeout
paths in a private chat. Roll back the speech mount, settings and extra
write root together by restoring the previous host generation.

## Apollo chat

Apply the dedicated Romozina key and OpenBao handoff before activating
Discovery. The primary profile uses qwen4-basalt for chat, compression
and session search, including the qwen alias. The model is text only.
Disable vision and keep one request in flight. Audio conversion still
runs on Discovery. This does not reserve capacity across other clients.

Verify the scoped credential can only see qwen4-basalt and can call it.
Render the credential with Vault Agent, then recreate the primary agent.
Run `just verify-hermes-secret-renders` to check ownership, permissions,
nonempty files and active consumers. Vault Agent can leave unchanged
files untouched. Their modification times cannot prove credential freshness.
A legacy template can also pass this metadata check. Verify that the active
template uses the dedicated handoff and check the allowed model with the
running agent before declaring the rollout complete.

Check the model in a new private session and verify both messaging adapters.
Keep the old server environment for rollback. Restoring the previous host
generation restores the previous model configuration and credential render.
Existing wiki jobs and memory exports are unchanged. Do not assume that
a voice transcript or a fact extracted from it remains private.

## Discovery rollout

From the reviewed desktop revision, run `just stage-romozina-skills` before
`just deploy-rs-preview discovery`. The staging recipe verifies the private
bundle against the committed digest and keeps each revision outside the
Nix store. Preview dependent restarts before running `just switch-discovery`.

After the gateway connects, run `just verify-hermes-secret-renders` and
`just verify-romozina`. The latter checks the running Vault Agent command,
the read-only skill mounts, the dedicated credential and model, the gateway
heartbeat and both adapters. A recent render timestamp alone cannot prove
the process uses the current template. These checks send no messages.

The credential timer checks once per minute. A valid changed key restarts
only the primary agent. If validation fails, inspect the renderer and proxy
health before retrying. Never print the environment or Docker inspection
data. For rollback, stage the previous reviewed skill revision and preview
and switch the corresponding host revision. Keep prior bundles until verified.

## Conduit mobile chat

Use the phone's system Tailscale client with the registered device identity,
tailnet DNS and subnet routes. Choose Hermes Agent and Responses API in
Conduit. Enter the HTTPS origin from the private SWAG runbook without a
`/v1` suffix. Keep certificate verification enabled. The token grants chat
access to an agent that can execute tools. Treat it as a privileged credential.

Before activation, save the generated token privately on the device.
Run `just seed-romozinha-conduit /absolute/path/to/handoff.secrets.json`
only with operator approval. The mode-0600 file must contain exactly
`ROMOZINHA_CONDUIT_TOKEN` with 32 random bytes encoded as unpadded base64url.
The recipe uses the bootstrap credential over stdin, creates only an absent
KV entry, and verifies the value. Remove the handoff after verification.
A different existing token requires a separate authorized rotation.

Preview the Discovery switch, check the Vault Agent and private gateway
with `just verify-romozinha-conduit` before activating the reviewed SWAG pin, then validate Nginx. Verify an
unregistered peer receives 403. From the registered phone verify model
discovery and a streamed chat. Conduit tests the Responses API with authenticated
GET requests to `/v1/capabilities` and `/v1/toolsets`. The latter exposes tool names.
The verification recipe checks both paths and `/v1/models` with and without credentials.
A 401 indicates failed authentication.
The mobile gateway listens only on a Unix socket shared with SWAG. It has no TCP listener. It pairs the rendered device token with the two running API keys
at startup and refreshes on device rotation or successful agent start.

### Saved mobile conversations

Discovery runs `hermes-conduit` with its own persistent `/opt/data` under
`homelab/apps/hermes-conduit`. It shares the Qwen route, persona, read-only
skills and restricted push publisher. Each container start generates a fresh
internal API key in a root-only runtime directory. The phone keeps its existing
token. The mobile container has no Discord or Telegram credentials, primary
state directory or wiki mount.

Chat, runs, response chains, push watches and history go exclusively to the
mobile instance. A missing mobile upstream must fail closed. The app can
create sessions and read its list, details and messages. The proxy denies
rename, deletion and fork. No old conversations or push registrations are
copied. Existing watches may still deliver from the primary profile. Start a
new chat after rollout and re-register push on the phone. Use the Schedule
screen for shared jobs. Tasks created through tools in mobile chat belong
to the mobile profile and do not appear on that screen.

Run `bash tests/hermes-healthchecks/conduit-history.sh` to check the
evaluated container and exercise isolated databases offline. After preview
and activation, run `just verify-romozinha-conduit` to check distinct live
mounts and authenticated list requests before enabling history in SWAG.
Do not log transcripts. Withdraw the outer routes first for rollback.
Keep the private data directory intact.

### Conduit schedules

The Schedule screen still uses the primary gateway. The registered phone can list all primary Romozinha jobs, including disabled jobs and
prompts from other sessions. It can create, edit, delete, pause, resume and
run jobs. Scheduled prompts may use agent tools. Treat the device as an
administrator of the entire Romozinha schedule. The token provides no
per-session isolation.

The list request uses exactly `GET /api/jobs?include_disabled=true`.
Only Hermes-generated 12-character lowercase hexadecimal IDs are accepted
for changes to individual jobs. Verify the list without displaying its body.
Exercise writes only against synthetic jobs in isolation. Removing the routes
withdraws access and leaves existing schedules running.

To withdraw access, remove the reviewed SWAG route first and revert the
host change. The OpenBao entry survives rollback. Revoke it separately.

## Android UnifiedPush

Stage the GitOps ntfy application first. Its image must pass the age check.
Before activation, save the read-only subscriber password privately on the
phone. Use the GitOps operator handoff with two independently generated,
unpadded base64url passwords of 32 bytes each. With separate authorization
run the GitOps bootstrap for the two bcrypt records, then
`just seed-romozinha-ntfy /absolute/path/to/ntfy-runtime.secrets.json`
here to store only the publisher password. Verify both transfers before
removing the handoff. No password belongs in the Nix store or Git.

Verify SWAG trusts the namespace CA and denies other peers. Verify that
Hermes reaches the expected HTTPS host before deploying this plugin.
Run `bash tests/hermes-healthchecks/conduit-push.sh` against the pinned
image, preview Discovery and check that chat remains healthy. Enable only
the mobile POST route for platform events after private delivery is ready.
The plugin restricts subscriptions and deliveries to the ntfy Android
endpoint. An absent credential prevents delivery. The dedicated credential
directory lets the sender read the replacement on its next attempt.

Use the phone's registered Tailscale connection. Set the private server as
the Android ntfy default and configure the read-only account. Select ntfy
in Conduit. Device registration and live tests require the phone owner.
For rollback remove the events route, revert the plugin, and then withdraw
ntfy and revoke its separate credentials. Keep the chat route unchanged.
