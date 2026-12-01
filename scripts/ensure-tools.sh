#!/usr/bin/env bash
# ffmpeg, the sandbox tools and the claude CLI for a runner, with every network call on a clock.
# 1 Dec 2026: the daily run sat 21.5 minutes silent in `apt-get update -qq && apt-get install -qq ffmpeg`
# (19:45:20 to 20:06:56 UTC, then 14 seconds of unpacking) and held the shared `desk` group for the whole time.
#   ensure-tools.sh [tool ...]    default: ffmpeg claude
#   ffmpeg        ffmpeg with its recommends (what the site, publish and webcheck runs used)
#   ffmpeg-lean   ffmpeg --no-install-recommends (what ci and the fixer used)
#   sandbox       bubblewrap and socat (the fixer agent's CLI sandbox)
#   claude        the claude CLI, pinned
set -u
ARCHIVES="${APT_ARCHIVES:-$HOME/apt-archives}"   # the .debs; the workflow caches this directory
NET=(-o Acquire::Retries=1 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20)
want=("$@"); [ ${#want[@]} -gt 0 ] || want=(ffmpeg claude)

pkgs=(); flags=(); npm_wanted=0; rc=0
for t in "${want[@]}"; do
  case "$t" in
    ffmpeg) command -v ffmpeg >/dev/null || pkgs+=(ffmpeg) ;;
    ffmpeg-lean) command -v ffmpeg >/dev/null || { pkgs+=(ffmpeg); flags=(--no-install-recommends); } ;;
    sandbox) command -v bwrap >/dev/null && command -v socat >/dev/null || pkgs+=(bubblewrap socat); flags=(--no-install-recommends) ;;
    claude) command -v claude >/dev/null || npm_wanted=1 ;;
    *) echo "unknown tool: $t" >&2; rc=2 ;;
  esac
done

apt_install() {
  mkdir -p "$ARCHIVES/partial"
  local apt=(sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get)
  local opts=(-y -qq "${NET[@]}" -o Dir::Cache::Archives="$ARCHIVES" -o APT::Sandbox::User=root "${flags[@]}")
  # first try without `update`: the runner image ships package lists, and cached .debs need no network at all
  timeout 150 "${apt[@]}" install "${opts[@]}" "${pkgs[@]}" && return 0
  echo "::warning::apt install without update failed; updating the lists once and retrying"
  timeout 150 "${apt[@]}" update -qq "${NET[@]}" || return 1
  timeout 150 "${apt[@]}" install "${opts[@]}" "${pkgs[@]}"
}

npm_install() {
  local n
  for n in 1 2; do   # one retry; ~/.npm is cached by the workflow
    timeout 180 npm install -g --silent --prefer-offline @anthropic-ai/claude-code@2.1.319 && return 0
    echo "::warning::npm install attempt $n failed"
  done
  return 1
}

if [ ${#pkgs[@]} -gt 0 ]; then apt_install || { echo "::error::apt install failed: ${pkgs[*]}"; rc=1; }; fi
if [ "$npm_wanted" = 1 ]; then npm_install || { echo "::error::claude CLI did not install"; rc=1; }; fi
exit $rc
