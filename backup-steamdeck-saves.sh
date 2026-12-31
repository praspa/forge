#!/usr/bin/env bash
# Back up your Forge saves from a Steam Deck to this PC over SSH.
#
#   ./backup-steamdeck-saves.sh                 # deck@steamdeck
#   ./backup-steamdeck-saves.sh 192.168.1.50    # or any host / IP
#   BACKUP_DIR=/mnt/usb ./backup-steamdeck-saves.sh
#   DECK_USER=deck ./backup-steamdeck-saves.sh
#
# Saves everything in ~/.forge on the Deck (quest, conquest and Adventure
# progress, decks, settings, achievements, replays), wherever the game was told
# to keep it. Logs and downloaded card images are left out.
#
# Each run makes a new dated file in ~/Backups/forge-steamdeck/ and checks it
# against the Deck. Old backups are never deleted, and nothing on the Deck is
# changed. Close Forge on the Deck first.
#
# To restore a backup, close Forge on the Deck, then:
#   scp <backup>.tar.gz deck@steamdeck:
#   ssh deck@steamdeck
#   mv ~/.forge ~/.forge.old            # keep the current saves, just in case
#   tar -xzf <backup>.tar.gz -C /
#
# SSH setup on the Deck is the same as for deploy-to-steamdeck.sh.
set -euo pipefail

DECK_HOST="steamdeck"
for arg in "$@"; do
    case "$arg" in
        -h|--help) sed -n '2,/^set -euo/{/^#/s/^# \{0,1\}//p}' "$0"; exit 0 ;;
        -*)        echo "Unknown option: $arg (try --help)" >&2; exit 1 ;;
        *)         DECK_HOST="$arg" ;;
    esac
done
DECK_USER="${DECK_USER:-deck}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/Backups/forge-steamdeck}"

say() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

command -v ssh >/dev/null || die "ssh is not installed (sudo apt install openssh-client)"
mkdir -p "$BACKUP_DIR" || die "Can't create ${BACKUP_DIR}"

# ---------------------------------------------------------- connection ---
# 'steamdeck' may only resolve as 'steamdeck.local' (mDNS) on some networks.
if ! getent hosts "$DECK_HOST" >/dev/null 2>&1 && getent hosts "${DECK_HOST}.local" >/dev/null 2>&1; then
    DECK_HOST="${DECK_HOST}.local"
fi

TARGET="${DECK_USER}@${DECK_HOST}"
TMP_DIR="$(mktemp -d)"
CTL="${TMP_DIR}/ctl"
WORK=""
SSH_OPTS=(-o ControlPath="$CTL" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10)

cleanup() {
    ssh "${SSH_OPTS[@]}" -O exit "$TARGET" >/dev/null 2>&1 || true
    rm -rf "$TMP_DIR"
    [[ -z "$WORK" ]] || rm -rf "$WORK"
}
trap cleanup EXIT

say "Connecting to ${TARGET}"
# Use an SSH key silently if one is set up; otherwise ask for the password once.
if ! ssh "${SSH_OPTS[@]}" -o BatchMode=yes -o ControlMaster=yes -o ControlPersist=120 -fN "$TARGET" 2>/dev/null; then
    read -r -s -p "Password for ${TARGET}: " DECK_PASS
    echo
    ASKPASS="${TMP_DIR}/askpass.sh"
    printf '#!/bin/sh\nprintf "%%s\\n" "$DECK_PASS"\n' > "$ASKPASS"
    chmod 700 "$ASKPASS"
    DECK_PASS="$DECK_PASS" SSH_ASKPASS="$ASKPASS" SSH_ASKPASS_REQUIRE=force DISPLAY="${DISPLAY:-:0}" \
        ssh "${SSH_OPTS[@]}" -o ControlMaster=yes -o ControlPersist=120 \
            -o PreferredAuthentications=password,keyboard-interactive -o NumberOfPasswordPrompts=1 \
            -fN "$TARGET" </dev/null \
        || die "Could not log in to ${TARGET}. Check the password, that the Deck is awake with SSH enabled (sudo systemctl enable --now sshd), and the host name/IP."
    unset DECK_PASS
    rm -f "$ASKPASS"
fi

# Runs on the Deck: deck_run <check|sums|tar>. Only reads there.
deck_run() {
    ssh "${SSH_OPTS[@]}" "$TARGET" "bash -s $1" <<'REMOTE'
set -euo pipefail
game="$HOME/Games/Forge"
profile="$game/forge.profile.properties"

# setting <key> <default>: a folder set in the game, relative to the game folder
setting() {
    local value=""
    [[ ! -f "$profile" ]] || value="$(sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$profile" | tail -n 1 | sed 's/[[:space:]]*$//')"
    [[ -n "$value" ]] || value="$2"
    [[ "$value" == /* ]] || value="$game/$value"
    printf '%s\n' "$value"
}
user="$(setting userDir "$HOME/.forge")"
decks="$(setting decksDir "$user/decks")"
constructed="$(setting decksConstructedDir "$decks/constructed")"

[[ -d "$user" ]] || { echo "No Forge saves found in $user on the Deck." >&2; exit 1; }

# Every file to back up, once each, without the leading /
files() {
    local dir
    for dir in "$user" "$decks" "$constructed"; do
        [[ -d "$dir" ]] || continue
        dir="$(realpath "$dir")"
        find -L "$dir" -path "$dir/networklogs" -prune -o -path "$dir/cache" -prune -o \
            -type f ! -path "$dir/forge.log" ! -path "$dir/forge.*.log" -printf '%p\0'
    done | sed -z 's|^/||' | sort -zu
    [[ ! -f "$profile" ]] || printf '%s\0' "${profile#/}"
}

cd /
case "$1" in
    check) if pgrep -f '[-]jar forge\.jar' >/dev/null; then
               echo "Forge is running on the Deck. Save, close it, and try again." >&2; exit 1
           fi ;;
    sums)  files | xargs -0r sha256sum -- ;;
    tar)   files | tar -chzf - --null --no-recursion -T - ;;
esac
REMOTE
}

# -------------------------------------------------------------- backup ---
deck_run check || die "Nothing was backed up."

WORK="$(mktemp -d "${BACKUP_DIR}/.partial.XXXXXX")"
say "Copying the saves"
deck_run sums > "${WORK}/sums" || die "Could not read the saves on the Deck. Nothing was backed up."
[[ -s "${WORK}/sums" ]] || die "The save folder on the Deck is empty. Nothing was backed up."
deck_run tar > "${WORK}/saves.tar.gz" || die "The copy failed. Nothing was backed up."

say "Checking the copy against the Deck"
mkdir "${WORK}/check"
tar -xzf "${WORK}/saves.tar.gz" -C "${WORK}/check" || die "The copy is damaged. Nothing was backed up, try again."
(cd "${WORK}/check" && sha256sum -c --quiet "${WORK}/sums") \
    || die "The copy doesn't match the Deck. Nothing was backed up, try again."

count()  { find "${WORK}/check" -type f "$@" | wc -l; }
BACKUP="${BACKUP_DIR}/forge-saves-$(date +%Y-%m-%d-%H%M%S).tar.gz"
mv -n "${WORK}/saves.tar.gz" "$BACKUP"
[[ ! -e "${WORK}/saves.tar.gz" ]] || die "${BACKUP} already exists, try again."

say "Done! ${BACKUP} ($(du -h "$BACKUP" | cut -f1))"
echo "    $(count) files, including $(count -path '*/quest/saves/*.dat') quest saves," \
     "$(count -path '*/adventure/*' -name '*.sav') Adventure saves and $(count -name '*.dck') decks"
echo "    To restore it, see: $(basename "$0") --help"
