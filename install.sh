#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case "${1:-}" in
  --web-only) shift; exec "$ROOT/scripts/setup-web.sh" "$@" ;;
  --skills-only) shift; exec python3 "$ROOT/scripts/install-skills.py" "$@" ;;
  --check|--dry-run|--list-packs) exec python3 "$ROOT/scripts/install-skills.py" "$@" ;;
  --help|-h)
    printf '%s\n' 'Usage: ./install.sh [--skills-only [--backup-conflicts] | --check | --dry-run | --web-only]' \
      'No arguments: install macOS studio tools and register all skills. Use --engine NAME or --pack NAME to select families.' \
      '--skills-only: register skills without installing packages or models.' \
      '--web-only: install/build the control center without reinstalling generation tools.' \
      '--check: verify skill symlinks; --dry-run: preview registration; --list-packs: list families and engines.'
    ;;
  --engine|--pack) exec "$ROOT/scripts/setup-macos.sh" "$@" ;;
  '') exec "$ROOT/scripts/setup-macos.sh" ;;
  *) echo "Unknown option: $1 (see --help)" >&2; exit 2 ;;
esac
