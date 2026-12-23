#!/usr/bin/env bash
# Run against an already cached, disposable PostgreSQL 18 image.
set -euo pipefail
docker(){
 case "$1" in
 inspect) echo docker.io/library/postgres:18;;
 info) echo "${TEST_STORAGE:-/fast}";;
 run) podman "$@";;
 *) return 1;;
 esac
}
restic(){
 if [ "$1" = snapshots ]; then printf '[{"id":"test","time":"%s"}]\n' "$(date -u -d "${WHEN:-now}" +%FT%TZ)";return; fi
 cat <<'SQL'
\connect other
INVALID SQL
\connect litellm
\restrict example1
CREATE TABLE public."LiteLLM_SpendLogs" ("startTime" int,status text,call_type text,proxy_server_request jsonb,response jsonb);
COPY public."LiteLLM_SpendLogs" ("startTime", status, call_type, proxy_server_request, response) FROM stdin;
SQL
 local message=${MESSAGE:-'{}'}
 for n in $(seq 1 ${COUNT:-1000});do printf '%s\tsuccess\tacompletion\t{"messages":[%s]}\t{"choices":[{"message":%s}]}\n' "$n" "$message" "$message";done
 cat <<'SQL'
\.
-- PostgreSQL database dump complete
\unrestrict example1
\connect next
INVALID SQL
-- PostgreSQL database cluster dump complete
SQL
}
export -f restic docker
bash scripts/postgres-rehearsal.sh
if COUNT=899 bash scripts/postgres-rehearsal.sh; then exit 1; fi
if WHEN="2 days ago" bash scripts/postgres-rehearsal.sh; then exit 1; fi
if MESSAGE=null bash scripts/postgres-rehearsal.sh; then echo 'accepted null messages' >&2; exit 1; fi
