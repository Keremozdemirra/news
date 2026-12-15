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
#   whisper       whisper.cpp's whisper-cli, two speech models (small scans, large-v3-turbo writes) and the voice detector, all pinned (clipshort.py: the captions of a clip
#                 that plays its own sound). Built from the release's source once and cached; a failure is a warning, never an error:
#                 without it the lane plays the clip silent in the reading design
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
# whisper.cpp v1.9.5, the tag's source archive (codeload), sha256 measured 2026-12-15. The models are huggingface files whose sha256 is the
# LFS object id the hub reports for them (x-linked-etag), read 2026-12-15 and checked again here after every download.
WH="${WHISPER_HOME:-$HOME/whisper}"
WH_SRC=https://codeload.github.com/ggml-org/whisper.cpp/tar.gz/refs/tags/v1.9.5
WH_SRC_SHA256=ff1a9053feb509ff9d7729703355541ae9690073a6b1c40eb692c962e0dc1720
WH_MODEL=https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin
WH_MODEL_SHA256=394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2
WH_SCAN=https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
WH_SCAN_SHA256=1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b
WH_VAD=https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin
WH_VAD_SHA256=29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf
NET=(-o Acquire::Retries=1 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20)
want=("$@"); [ ${#want[@]} -gt 0 ] || want=(ffmpeg claude)

pkgs=(); flags=(); npm_wanted=0; rc=0; ffmpeg_wanted=0; whisper_wanted=0
for t in "${want[@]}"; do
  case "$t" in
    ffmpeg) command -v ffmpeg >/dev/null || { pkgs+=(ffmpeg); ffmpeg_wanted=1; } ;;
    ffmpeg-lean) command -v ffmpeg >/dev/null || { pkgs+=(ffmpeg); ffmpeg_wanted=1; flags=(--no-install-recommends); } ;;
    sandbox) command -v bwrap >/dev/null && command -v socat >/dev/null || pkgs+=(bubblewrap socat); flags=(--no-install-recommends) ;;
    claude) command -v claude >/dev/null || npm_wanted=1 ;;
    whisper) whisper_wanted=1 ;;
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

# one pinned download into $WH/$2, checked against $3 before it is kept
wh_get() {
  local n
  for n in 1 2; do
    curl -fsSL --connect-timeout 20 --max-time 120 -o "$WH/$2.part" "$1" && break
    echo "::warning::whisper download $2 attempt $n failed"
    [ "$n" = 2 ] && { rm -f "$WH/$2.part"; return 1; }
  done
  [ "$(sha256sum "$WH/$2.part" | cut -d' ' -f1)" = "$3" ] || { echo "::warning::whisper $2 sha256 mismatch (expected $3)"; rm -f "$WH/$2.part"; return 1; }
  mv "$WH/$2.part" "$WH/$2"
}

# whisper-cli built from the pinned source (static, no CPU-specific code: the cached binary runs on any runner), the model and the
# voice detector; a cached set is reused when its pins match
whisper_install() {
  local pins="$WH_SRC_SHA256 $WH_MODEL_SHA256 $WH_SCAN_SHA256 $WH_VAD_SHA256" tmp
  if [ "$(cat "$WH/.pins" 2>/dev/null)" != "$pins" ] || [ ! -x "$WH/whisper-cli" ]; then
    command -v cmake >/dev/null || { echo "::warning::whisper: no cmake on this runner"; return 1; }
    rm -rf "$WH"; mkdir -p "$WH"
    tmp=$(mktemp -d) || return 1
    curl -fsSL --connect-timeout 20 --max-time 60 -o "$tmp/w.tgz" "$WH_SRC" || { rm -rf "$tmp"; return 1; }
    [ "$(sha256sum "$tmp/w.tgz" | cut -d' ' -f1)" = "$WH_SRC_SHA256" ] || { echo "::warning::whisper source sha256 mismatch"; rm -rf "$tmp"; return 1; }
    tar -xzf "$tmp/w.tgz" -C "$tmp" --strip-components=1 || { rm -rf "$tmp"; return 1; }
    timeout 300 cmake -S "$tmp" -B "$tmp/build" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF \
      -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON > /dev/null &&
      timeout 300 cmake --build "$tmp/build" -j --target whisper-cli > /dev/null &&
      cp "$tmp/build/bin/whisper-cli" "$WH/whisper-cli" || { echo "::warning::whisper build failed"; rm -rf "$tmp"; return 1; }
    rm -rf "$tmp"
    wh_get "$WH_MODEL" model.bin "$WH_MODEL_SHA256" && wh_get "$WH_SCAN" scan.bin "$WH_SCAN_SHA256" && wh_get "$WH_VAD" vad.bin "$WH_VAD_SHA256" || return 1
    "$WH/whisper-cli" -h > /dev/null 2>&1 || { echo "::warning::whisper-cli does not run"; return 1; }
    echo "$pins" > "$WH/.pins"   # written last: a half-made directory is never trusted by the cache
  fi
  echo "whisper ready: $WH"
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
# no rc change: a runner without whisper still makes the video (the clip silent, the reading design)
if [ "$whisper_wanted" = 1 ]; then whisper_install || echo "::warning::whisper not installed: a clip plays silent in the reading design"; fi
if [ "$npm_wanted" = 1 ]; then npm_install || { echo "::error::claude CLI did not install"; rc=1; }; fi
exit $rc
