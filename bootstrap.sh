#!/usr/bin/env bash
# Set up the music mastering agent on a new machine (macOS or Debian/Ubuntu).
# Safe to re-run: it skips anything already installed and updates an existing clone.
#
#   curl -fsSL https://raw.githubusercontent.com/DanielMS93/music-mastering-agent/main/bootstrap.sh | bash
#   bash bootstrap.sh [install-dir]        default: ~/music-mastering-agent
set -euo pipefail

REPO="DanielMS93/music-mastering-agent"
DIR="${1:-$HOME/music-mastering-agent}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

say()  { printf '\n==> %s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

install_pkgs() {
  local missing=()
  for p in "$@"; do have "$p" || missing+=("$p"); done
  [ ${#missing[@]} -eq 0 ] && return 0
  say "Installing ${missing[*]}"
  if [ "$(uname)" = "Darwin" ]; then
    if ! have brew; then
      say "Installing Homebrew (asks for your password)"
      /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" </dev/tty
      export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
    fi
    brew install "${missing[@]}"
  elif have apt-get; then
    sudo apt-get update -qq && sudo apt-get install -y "${missing[@]}"
  else
    echo "Please install these yourself, then re-run: ${missing[*]}" >&2
    exit 1
  fi
}

install_pkgs git curl
install_pkgs ffmpeg || echo "ffmpeg not installed (optional: MP3 preview and M4A decoding)"

if ! have uv; then
  say "Installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

if ! have claude; then
  say "Installing Claude Code"
  curl -fsSL https://claude.ai/install.sh | bash
fi

if [ -d "$DIR/.git" ]; then
  say "Updating $DIR"
  git -C "$DIR" pull --ff-only
else
  say "Cloning into $DIR"
  git clone "https://github.com/$REPO.git" "$DIR"
fi

cd "$DIR"
say "Installing Python dependencies"
uv sync
say "Running tests"
uv run pytest -q

say "Ready."
echo "  cd \"$DIR\" && claude"
echo "  then: /master path/to/your-mix.wav"
have afconvert || echo "  Note: the AAC codec check is skipped on this machine (it needs macOS)."
