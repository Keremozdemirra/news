#!/usr/bin/env bash
# ffmpeg, the sandbox tools and the claude CLI for a runner, with every network call on a clock.
# 1 Dec 2026: the daily run sat 21.5 minutes silent in `apt-get update -qq && apt-get install -qq ffmpeg`
# (19:45:20 to 20:06:56 UTC, then 14 seconds of unpacking) and held the shared `desk` group for the whole time.
#   ensure-tools.sh [tool ...]    default: ffmpeg claude
#   ffmpeg        ffmpeg with its recommends (what the site, publish and webcheck runs used)
#   ffmpeg-lean   ffmpeg --no-install-recommends (what ci and the fixer used)
#                 both ffmpeg variants fall back to a pinned static build when apt fails (see static_ffmpeg)
#   sandbox       bubblewrap and socat (the fixer agent's CLI sandbox)
#   claude        the claude CLI, pinned
#   cutout        the Linux cut-out provider (aidaily/cutout.py): onnxruntime, numpy and Pillow by hash (requirements-cutout.txt)
#                 and the model file u2net_human_seg.onnx by sha256. A failure here is a warning, never an error: a cover
#                 without a cut-out is drawn all the same.
set -u
ARCHIVES="${APT_ARCHIVES:-$HOME/apt-archives}"   # the .debs; the workflow caches this directory
STATIC="${FFMPEG_STATIC_DIR:-$HOME/ffmpeg-static}"   # the extracted binaries; the workflow caches this directory too
# Second source for ffmpeg, used only when apt fails (1 Dec 2026 ~20:51 UTC: the runner's apt mirror was down, ci red after 2x150 s).
# BtbN/FFmpeg-Builds, a fixed autobuild tag (never "latest"), the 8.1 branch, linux64 GPL (libx264, aac, libwebp, libvpx, libmp3lame, libopus).
# sha256 is the one in that release's own checksums.sha256, read 2026-12-01:
#   https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/checksums.sha256
FF_TAG=autobuild-2026-11-30-12-45
FF_FILE=ffmpeg-n8.1.3-1018-g945159fc5b-linux64-gpl-8.1.tar.xz
FF_SHA256=3bd3f0fbc19de29dc1ab395ca8539cd4f202d6a95be6a7ff7a8e2ddb966f92da
FF_URL="https://github.com/BtbN/FFmpeg-Builds/releases/download/$FF_TAG/$FF_FILE"
NET=(-o Acquire::Retries=1 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20)
want=("$@"); [ ${#want[@]} -gt 0 ] || want=(ffmpeg claude)

pkgs=(); flags=(); npm_wanted=0; rc=0; ffmpeg_wanted=0; cutout_wanted=0
for t in "${want[@]}"; do
  case "$t" in
    ffmpeg) command -v ffmpeg >/dev/null || { pkgs+=(ffmpeg); ffmpeg_wanted=1; } ;;
    ffmpeg-lean) command -v ffmpeg >/dev/null || { pkgs+=(ffmpeg); ffmpeg_wanted=1; flags=(--no-install-recommends); } ;;
    sandbox) command -v bwrap >/dev/null && command -v socat >/dev/null || pkgs+=(bubblewrap socat); flags=(--no-install-recommends) ;;
    claude) command -v claude >/dev/null || npm_wanted=1 ;;
    cutout) cutout_wanted=1 ;;
    *) echo "unknown tool: $t" >&2; rc=2 ;;
  esac
done

apt_install() {
  mkdir -p "$ARCHIVES/partial"
  local apt=(sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get)
  local opts=(-y -qq "${NET[@]}" -o Dir::Cache::Archives="$ARCHIVES" -o APT::Sandbox::User=root "${flags[@]}")
  # first try without `update`: the runner image ships package lists, and cached .debs need no network at all
  # 90 + 45 + 90 s at most: a healthy install takes 15 to 30 s, and every second here is a second the `desk` group is held
  timeout 90 "${apt[@]}" install "${opts[@]}" "${pkgs[@]}" && return 0
  echo "::warning::apt install without update failed; updating the lists once and retrying"
  timeout 45 "${apt[@]}" update -qq "${NET[@]}" || return 1
  timeout 90 "${apt[@]}" install "${opts[@]}" "${pkgs[@]}"
}

# 2 Dec 2026 (daily run 46830434489): the cache never saved, so every run paid for the install again (345 s at worst; 28 min
# on 1 Dec). The cache action tars ~/apt-archives as the runner user, but apt runs through sudo and leaves `lock` and
# `partial/` owned by root: "tar: ../../../apt-archives/lock: Cannot open: Permission denied", "Failed to save". Hand the
# directory to the runner, and keep out what is not a finished .deb.
release_archives() {
  [ -d "$ARCHIVES" ] || return 0
  sudo rm -f "$ARCHIVES/lock" 2>/dev/null || true
  sudo rm -rf "$ARCHIVES/partial" 2>/dev/null || true
  sudo chown -R "$(id -u):$(id -g)" "$ARCHIVES" 2>/dev/null || true
  mkdir -p "$ARCHIVES/partial"
}

# The CLI comes from tools/claude-cli/package-lock.json through `npm ci`: every package, the platform binary included,
# is checked against the integrity hash in the lock, and a version or hash that differs fails the install. It replaces
# `npm install -g @anthropic-ai/claude-code@2.1.319`, which pinned the version and trusted whatever the registry served
# under it (2 Dec 2026 audit; the CLI runs beside the posting tokens).
CLI_DIR="$(cd "$(dirname "$0")/.." && pwd)/tools/claude-cli"
npm_install() {
  local n bin
  for n in 1 2; do   # one retry; ~/.npm is cached by the workflow
    timeout 180 npm ci --silent --prefer-offline --no-audit --no-fund --prefix "$CLI_DIR" && break
    echo "::warning::npm ci attempt $n failed"
    [ "$n" = 2 ] && return 1
  done
  bin="$CLI_DIR/node_modules/.bin"
  export PATH="$bin:$PATH"
  [ -z "${GITHUB_PATH:-}" ] || echo "$bin" >> "$GITHUB_PATH"   # later steps
  # this step too (2 Dec 2026 review): GITHUB_PATH reaches only LATER steps and a child process cannot change its caller's PATH,
  # yet publish.yml (Shorts) and voiced-brief.yml run `python3 -m aidaily ...` in the same block, and copy.py calls `claude` by name.
  # The old `npm install -g` put it on the runner's PATH at once; /usr/local/bin does the same. The two callers also export PATH
  # themselves, so a runner without passwordless sudo cannot hide this.
  sudo ln -sf "$bin/claude" /usr/local/bin/claude 2>/dev/null || true
  command -v claude >/dev/null
}

# ffmpeg and ffprobe from the pinned static tarball: a cached copy is reused, a download must match FF_SHA256 before anything is unpacked
static_ffmpeg() {
  if ! { [ -x "$STATIC/ffmpeg" ] && [ -x "$STATIC/ffprobe" ] && [ "$(cat "$STATIC/.sha256" 2>/dev/null)" = "$FF_SHA256" ]; }; then
    local tmp n
    tmp=$(mktemp -d) || return 1
    for n in 1 2; do   # one retry, 60 s each (the file is 80 MB; GitHub serves it in seconds when it is up)
      curl -fsSL --connect-timeout 20 --max-time 60 -o "$tmp/ff.tar.xz" "$FF_URL" && break
      echo "::warning::static ffmpeg download attempt $n failed"
      [ "$n" = 2 ] && { rm -rf "$tmp"; return 1; }
    done
    if [ "$(sha256sum "$tmp/ff.tar.xz" | cut -d' ' -f1)" != "$FF_SHA256" ]; then
      echo "::error::static ffmpeg sha256 mismatch (expected $FF_SHA256)"; rm -rf "$tmp"; return 1
    fi
    rm -rf "$STATIC"; mkdir -p "$STATIC"
    tar -xJf "$tmp/ff.tar.xz" -C "$STATIC" --strip-components=2 --wildcards '*/bin/ffmpeg' '*/bin/ffprobe' || { rm -rf "$tmp" "$STATIC"; return 1; }
    rm -rf "$tmp"
    "$STATIC/ffmpeg" -version >/dev/null 2>&1 || { echo "::error::static ffmpeg does not run"; rm -rf "$STATIC"; return 1; }
    echo "$FF_SHA256" > "$STATIC/.sha256"   # written last: a half-made directory is never trusted by the cache
  fi
  export PATH="$STATIC:$PATH"
  [ -z "${GITHUB_PATH:-}" ] || echo "$STATIC" >> "$GITHUB_PATH"   # later steps
  # this step too: callers run ffmpeg right after this script, and a child process cannot change their PATH
  sudo ln -sf "$STATIC/ffmpeg" "$STATIC/ffprobe" /usr/local/bin/ 2>/dev/null || true
  command -v ffmpeg >/dev/null
}

# 7 Dec 2026: cut-outs where the desk publishes. The model is u2net_human_seg.onnx, 175,997,641 bytes, from the rembg project's
# release v0.0.0 (https://github.com/danielgatis/rembg/releases/tag/v0.0.0; rembg is MIT). The weights are Xuebin Qin's U-2-Net
# (https://github.com/xuebinqin/U-2-Net, Apache License 2.0). Read 7 Dec 2026: the U-2-Net README says the human-segmentation
# model was trained on the Supervisely Person Dataset, whose posted terms are non-commercial; neither repository states a
# licence for the weights apart from the repository's Apache 2.0. The sha256 below is the file's own, computed on 7 Dec 2026.
# ~/cutout is what the workflow caches; assets/cache/models is a link to its models directory.
CUT_DIR="${CUTOUT_DIR:-$HOME/cutout}"
CUT_URL="https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx"
CUT_SHA256=01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cutout_install() {
  local model="$CUT_DIR/models/u2net_human_seg.onnx" req="$ROOT_DIR/requirements-cutout.txt" mark n tmp
  mkdir -p "$CUT_DIR/models" "$CUT_DIR/site" "$ROOT_DIR/assets/cache"
  if [ "$(sha256sum "$model" 2>/dev/null | cut -d' ' -f1)" != "$CUT_SHA256" ]; then
    tmp=$(mktemp) || return 1
    for n in 1 2; do
      curl -fsSL --connect-timeout 20 --max-time 120 -o "$tmp" "$CUT_URL" && break
      echo "::warning::cut-out model download attempt $n failed"
      [ "$n" = 2 ] && { rm -f "$tmp"; return 1; }
    done
    if [ "$(sha256sum "$tmp" | cut -d' ' -f1)" != "$CUT_SHA256" ]; then
      echo "::warning::cut-out model sha256 mismatch (expected $CUT_SHA256); not used"; rm -f "$tmp"; return 1
    fi
    mv "$tmp" "$model"
  fi
  rm -rf "$ROOT_DIR/assets/cache/models"; ln -sfn "$CUT_DIR/models" "$ROOT_DIR/assets/cache/models"
  mark="$CUT_DIR/site/.installed-$(sha256sum "$req" | cut -c1-16)"
  if [ ! -f "$mark" ]; then
    rm -rf "$CUT_DIR/site"; mkdir -p "$CUT_DIR/site"
    timeout 240 python3 -m pip install --quiet --require-hashes --only-binary=:all: --no-deps --target "$CUT_DIR/site" -r "$req" || return 1
    touch "$mark"
  fi
  export PYTHONPATH="$CUT_DIR/site${PYTHONPATH:+:$PYTHONPATH}"
  [ -z "${GITHUB_ENV:-}" ] || echo "PYTHONPATH=$PYTHONPATH" >> "$GITHUB_ENV"   # later steps
  PYTHONPATH="$PYTHONPATH" python3 -c "import onnxruntime, numpy, PIL" 2>/dev/null
}

if [ ${#pkgs[@]} -gt 0 ]; then
  if ! apt_install; then
    if [ "$ffmpeg_wanted" = 1 ]; then
      echo "::warning::apt install failed; trying the pinned static ffmpeg ($FF_TAG)"
      static_ffmpeg || { echo "::error::apt install failed: ${pkgs[*]}; static ffmpeg failed too"; rc=1; }
      # the other apt packages (sandbox) have no second source
      for p in "${pkgs[@]}"; do [ "$p" = ffmpeg ] || { echo "::error::apt install failed: $p"; rc=1; }; done
    else
      echo "::error::apt install failed: ${pkgs[*]}"; rc=1
    fi
  fi
fi
release_archives
if [ "$npm_wanted" = 1 ]; then npm_install || { echo "::error::claude CLI did not install"; rc=1; }; fi
if [ "$cutout_wanted" = 1 ]; then cutout_install || echo "::warning::cut-outs are not available on this run; covers are drawn without them"; fi
exit $rc
