#!/usr/bin/env bash
# Restore only LiteLLM. Keep the dump out of files, shell arguments and logs.
set -euo pipefail
image=$(docker inspect postgres --format '{{.Image}}')
root=$(docker info --format '{{.DockerRootDir}}')
(( $(df -B1 --output=avail "$root" | tail -1) > 80 * 1024 ** 3 ))
meta=$(restic snapshots --tag postgres --json | jq -e 'max_by(.time)')
age=$(( $(date +%s) - $(date -d "$(jq -er '.time' <<<"$meta")" +%s) ))
(( age >= 0 && age < 108000 ))
snapshot=$(jq -er '.id' <<<"$meta")
query=$(cat <<'SQL'
SELECT count(*) FROM (
  SELECT proxy_server_request,response FROM public."LiteLLM_SpendLogs"
  WHERE status='success' AND call_type='acompletion'
  ORDER BY "startTime" DESC LIMIT 1000
) s WHERE jsonb_typeof((proxy_server_request #> '{messages,0}')::jsonb) = 'object'
      AND jsonb_typeof((response #> '{choices,0,message}')::jsonb) = 'object'
SQL
)
restic dump "$snapshot" /postgres.sql | perl -ne '
  if (/^\\connect litellm\s*$/) { $take=1; $db++; next }
  if ($take) {
    die "unexpected database boundary" if /^\\connect /;
    if (/^COPY public\."LiteLLM_SpendLogs" /) { $copy=1 }
    elsif ($copy && /^\\\.$/) { $copy=0; $done++ }
    elsif ($copy) { $rows++ }
    $footer=1 if /^-- PostgreSQL database dump complete/;
    print;
    if ($footer && /^\\unrestrict /) { $take=0; $closed++ }
  }
  $end=1 if /^-- PostgreSQL database cluster dump complete/;
  END {
    die "incomplete PostgreSQL backup" unless $db==1 && $done==1 && $closed==1 && $end && $rows>0;
    print qq{SELECT 1 / (count(*) = $rows)::int FROM public."LiteLLM_SpendLogs";\n};
  }
' | docker run --rm --pull never --network none --log-driver none --cap-drop ALL \
  --security-opt no-new-privileges --user postgres --memory 4g --cpus 2 --pids-limit 150 \
  -e "QUERY=$query" -i --entrypoint sh "$image" -ec '
    export PGDATA=/tmp/restore PGHOST=/tmp PGUSER=homelab
    initdb -U homelab --auth-local=trust --auth-host=reject >/dev/null 2>&1
    pg_ctl -w start -l /tmp/restore.log -o "-k /tmp -h \"\"" >/dev/null
    createdb litellm
    psql -Xq -v ON_ERROR_STOP=1 -d litellm >/dev/null 2>&1
    psql -XqAt -v ON_ERROR_STOP=1 -d litellm -c "$QUERY" | grep -qxE "9[0-9]{2}|1000"
    pg_ctl -m fast -w stop >/dev/null
  '
