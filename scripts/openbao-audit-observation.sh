#!/usr/bin/env bash
# Run entirely on Discovery. Only the final aggregate may cross SSH.
set -euo pipefail
export LC_ALL=C
audit=/var/log/openbao/audit.json
files=("$audit.1" "$audit")

privilege=()
if (( EUID != 0 )); then privilege=(sudo -n); fi

identities() {
    # GNU stat %f is file type plus mode in hex. 8180 means regular, 0600.
    "${privilege[@]}" stat -c '%d:%i %f' "${files[@]}" |
        awk '$2 == "8180" {print $1; ids[$1]++}
             END {if (length(ids) != 2) exit 1}'
}

before=$(identities)
result=$(
    "${privilege[@]}" cat "${files[@]}" | jq -nce '
        def blank: type != "string" or test("^[[:space:]]*$");
        def change:
            (.request.operation | IN("create", "update", "delete")) and
            (.request.path | test("^sys/(policy|policies/(acl|rgp|egp))/[^/]+$"));
        (now | floor) as $end |
        reduce inputs as $event (
            {prior:false, responses:0, denied:0, policy_changes:0, errors:0};
            # jq normalizes impossible calendar dates. Check the canonical UTC second.
            ($event.time | sub("[.][0-9]{1,9}Z$"; "Z")) as $stamp |
            ($stamp | fromdateiso8601) as $time |
            if ($time | todateiso8601) != $stamp or
               ($event.type | IN("request", "response") | not) or
               ($event | has("error") and (.error | type) != "string") or
               ($event.request.operation | blank) or
               ($event.request.path | blank) then error("unexpected event")
            elif $time < $end - 3600 then .prior = true
            elif $time >= $end or $event.type == "request" then .
            else
                .responses += 1 |
                ($event.error // "") as $err |
                if $err != "" then
                    .errors += 1 |
                    if ($err | contains("permission denied")) then .denied += 1 else . end
                elif ($event | change) then .policy_changes += 1
                else . end
            end
        ) |
        if .prior == false then error("short window")
        elif .responses == 0 then {responses:0, denied:null, policy_changes:null, errors:null}
        else del(.prior) end | .window_end_seconds = $end
    ' 2>/dev/null
)
after=$(identities)
[[ "$before" == "$after" ]]
printf '%s\n' "$result"
