#!/usr/bin/env bash
# Records a release in Vermicelli and waits for it. Settings come from the environment, see action.yml.
set -uo pipefail

fail() { echo "::error title=Vermicelli::$(clean "$1")"; exit 1; }
# One line without control characters: an answer must not add workflow commands or outputs.
clean() { printf '%s' "$1" | tr '\r\n' '  ' | tr -d '\000-\037'; }
output() { printf '%s=%s\n' "$1" "$(clean "$2")" >> "${GITHUB_OUTPUT:-/dev/null}"; }
summary() { printf '%s\n' "$(clean "$1")" >> "${GITHUB_STEP_SUMMARY:-/dev/null}"; }
answer() { jq -r "$1 // empty" 2>/dev/null <<< "$BODY"; }

# Sets CODE and BODY. The key goes in through standard input, so it is not in the list of processes.
request() {
    local reply
    reply=$(printf 'X-API-Key: %s\n' "$VERMICELLI_API_KEY" | curl -sS --connect-timeout 10 --max-time 60 -H @- -w '\n%{http_code}' "$@" 2>&1)
    CODE=${reply##*$'\n'}
    BODY=${reply%$'\n'*}
}

URL=${VERMICELLI_URL:-}
URL=${URL%/}
APP=${VERMICELLI_APP_ID:-}
WAIT=${VERMICELLI_WAIT:-0}
VERSION=${VERMICELLI_VERSION:-}
CREATED=''
[[ $URL =~ ^https?://[^[:space:]]+$ ]] || fail 'Set "url" to the address of your Vermicelli, for example https://vermicelli.example.com.'
[[ $APP =~ ^[0-9]+$ ]] || fail 'Set "app-id" to the number of the application in Vermicelli.'
[[ -n ${VERMICELLI_API_KEY:-} ]] || fail '"api-key" is empty. Add the key to the secrets of this repository. Workflows started from a fork do not get secrets.'
[[ $WAIT =~ ^[0-9]{1,5}$ ]] || fail '"wait" is a number of seconds.'
command -v jq > /dev/null || fail 'jq is not installed on this runner.'

if [[ -z $VERSION ]]; then
    # Without notes, the pushed commits: Vermicelli makes a list of them and finds a release by any of them.
    COMMITS='[]'
    if [[ -z ${VERMICELLI_NOTES:-} && -r ${GITHUB_EVENT_PATH:-} ]]; then
        COMMITS=$(jq -c '[.commits[]? | {id, message}] | if all(.[]; .message | test("^merge "; "i")) then [] else . end' "$GITHUB_EVENT_PATH" 2>/dev/null || echo '[]')
        [[ $COMMITS == '[]' ]] && VERMICELLI_NOTES=$(jq -r '.head_commit.message // empty' "$GITHUB_EVENT_PATH" 2>/dev/null)
    fi
    PAYLOAD=$(jq -n --arg notes "${VERMICELLI_NOTES:-}" --arg commit "${VERMICELLI_COMMIT:-}" --slurpfile commits <(printf '%s' "$COMMITS") \
        '(if $notes != "" then {release_notes: $notes} elif $commits[0] != [] then {commits: $commits[0]} else {} end)
         + (if $commit == "" then {} else {commit: $commit} end)')
    # Not repeated on a failure: the release may have been recorded already.
    request -X POST -H 'Content-Type: application/json' --data-binary @<(printf '%s' "$PAYLOAD") "$URL/app/$APP/update_version"
    VERSION=$(answer .new_version)
    if [[ $CODE != 200 || -z $VERSION ]]; then
        REASON=$(answer .error)
        [[ $CODE == 000 || -z $CODE ]] && REASON="could not reach $URL: $BODY"
        fail "The release was not recorded: ${REASON:-the server answered $CODE}"
    fi
    CREATED=1
    output application-url "$(answer .application_url)"
    summary "Released **$VERSION** in [Vermicelli]($(answer .application_url))."
    echo "Released $(clean "$VERSION")"
fi
output version "$VERSION"
[[ -n $CREATED && $WAIT == 0 ]] && exit 0

QUERY="version=$(jq -rn --arg value "$VERSION" '$value|@uri')"
[[ -n ${VERMICELLI_ENVIRONMENT:-} ]] && QUERY+="&environment=$(jq -rn --arg value "$VERMICELLI_ENVIRONMENT" '$value|@uri')"
DEADLINE=$((SECONDS + WAIT))
MESSAGE=''
STATUS=''
while true; do
    request "$URL/app/$APP/release_status?$QUERY"
    if [[ $CODE == 200 ]]; then
        STATUS=$(answer .status)
        MESSAGE=$(answer .message)
        echo "[$(clean "$STATUS")] $(clean "$MESSAGE")"
        case $STATUS in
            verified)
                if [[ ${VERMICELLI_REQUIRE_COMMIT:-false} != true || $(answer .commit_verified) == true ]]; then
                    output status "$STATUS"
                    summary "$MESSAGE"
                    exit 0
                fi
                MESSAGE="$VERSION runs, but no deployment reports the released commit." ;;
            unmonitored | skipped | untracked | withdrawn) break ;;   # waiting will not change these
        esac
    elif [[ $CODE =~ ^4 && $CODE != 429 ]]; then
        REASON=$(answer .error)
        fail "The status of $VERSION could not be read: ${REASON:-the server answered $CODE}"
    else
        MESSAGE="The status of $VERSION could not be read, the server answered ${CODE:-nothing}."   # it may be restarting
        echo "$(clean "$MESSAGE")"
    fi
    ((SECONDS + ${VERMICELLI_POLL:-15} > DEADLINE)) && break
    sleep "${VERMICELLI_POLL:-15}"
done
output status "$STATUS"
summary "$MESSAGE"
fail "$VERSION was not confirmed: $MESSAGE"
