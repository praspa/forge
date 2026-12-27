#!/usr/bin/env bash
# Build Forge (Adventure + Classic, the controller-friendly client) and copy it
# to a Steam Deck over SSH.
#
#   ./deploy-to-steamdeck.sh                 # deck@steamdeck
#   ./deploy-to-steamdeck.sh 192.168.1.50    # or any host / IP
#   ./deploy-to-steamdeck.sh --build-only    # just build + make Forge.tar.gz
#   ./deploy-to-steamdeck.sh --skip-build    # re-send the last build
#   DECK_USER=deck ./deploy-to-steamdeck.sh
#
# Installs to /home/deck/Games/Forge/ and gives you Forge.sh to add in Steam as
# a "Non-Steam Game". A Java runtime is bundled, so nothing is installed on the
# Deck. Saves, decks and card images live in ~/.forge and ~/.cache/forge there
# and are never touched.
#
# Needs curl, rsync, ssh, zip and python3 here. Maven and a JDK are downloaded
# into .steamdeck/ if you don't have them.
#
# One-time setup on the Deck (Desktop Mode -> Konsole):
#   passwd                              # give the 'deck' user a password
#   sudo systemctl enable --now sshd    # turn on SSH
set -euo pipefail

GAME_NAME="Forge"
MAVEN_VERSION="3.9.16"
JAVA_MAJOR=17

BUILD_ONLY=0
SKIP_BUILD=0
DECK_HOST="steamdeck"
for arg in "$@"; do
    case "$arg" in
        --build-only) BUILD_ONLY=1 ;;
        --skip-build) SKIP_BUILD=1 ;;
        -h|--help)    sed -n '2,/^set -euo/{/^#/s/^# \{0,1\}//p}' "$0"; exit 0 ;;
        -*)           echo "Unknown option: $arg (try --help)" >&2; exit 1 ;;
        *)            DECK_HOST="$arg" ;;
    esac
done
DECK_USER="${DECK_USER:-deck}"
REMOTE_DIR="/home/${DECK_USER}/Games/${GAME_NAME}"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="${PROJECT_DIR}/.steamdeck"
BUILD_DIR="${WORK_DIR}/build/${GAME_NAME}"

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null || die "$1 is not installed (sudo apt install $2)"; }

need curl curl
need python3 python3
need rsync rsync
need zip zip
[[ "$BUILD_ONLY" == 1 ]] || need ssh openssh-client

# --------------------------------------------------------------- tools ---
# fetch <url> <sha tool> <checksum> <dir>: download, verify and unpack a tarball
fetch() {
    local url="$1" sum_tool="$2" sum="$3" dir="$4"
    local tmp="${dir}.partial"
    rm -rf "$tmp"; mkdir -p "$tmp"
    curl -fL --progress-bar "$url" -o "$tmp/archive.tar.gz" || die "Download failed: $url"
    echo "$sum  $tmp/archive.tar.gz" | "$sum_tool" -c --quiet - || die "Checksum mismatch: $url"
    mkdir "$tmp/files"
    tar -xzf "$tmp/archive.tar.gz" -C "$tmp/files" --strip-components=1
    rm -rf "$dir"; mv "$tmp/files" "$dir"; rm -rf "$tmp"
}

# fetch_java <jdk|jre>: Eclipse Temurin, built against an old glibc so it runs on SteamOS
fetch_java() {
    local type="$1" dir="${WORK_DIR}/$1" info
    [[ -x "$dir/bin/java" ]] && return
    say "Downloading a Java ${JAVA_MAJOR} ${type}"
    info="$(curl -fsS "https://api.adoptium.net/v3/assets/latest/${JAVA_MAJOR}/hotspot?architecture=x64&os=linux&vendor=eclipse&image_type=${type}" \
        | python3 -I -c 'import json, sys; p = json.load(sys.stdin)[0]["binary"]["package"]; print(p["link"], p["checksum"])')" \
        || die "Could not look up the Java download"
    fetch "${info% *}" sha256sum "${info#* }" "$dir"
}

mkdir -p "$WORK_DIR"

if [[ "$SKIP_BUILD" == 1 ]]; then
    [[ -f "${BUILD_DIR}/forge.jar" ]] || die "No previous build in ${BUILD_DIR}, run without --skip-build first"
else
    # ----------------------------------------------------------- build ---
    if [[ -z "${JAVA_HOME:-}" || ! -x "${JAVA_HOME}/bin/javac" ]]; then
        fetch_java jdk
        export JAVA_HOME="${WORK_DIR}/jdk"
    fi
    fetch_java jre

    MVN="$(command -v mvn || true)"
    if [[ -z "$MVN" ]]; then
        MVN="${WORK_DIR}/maven/bin/mvn"
        if [[ ! -x "$MVN" ]]; then
            say "Downloading Maven ${MAVEN_VERSION}"
            url="https://archive.apache.org/dist/maven/maven-3/${MAVEN_VERSION}/binaries/apache-maven-${MAVEN_VERSION}-bin.tar.gz"
            sum="$(curl -fsS "${url}.sha512")" || die "Could not look up the Maven checksum"
            fetch "$url" sha512sum "${sum%% *}" "${WORK_DIR}/maven"
        fi
    fi

    say "Building the Forge client (the first build downloads its libraries, later ones are quicker)"
    cd "$PROJECT_DIR"
    rm -f forge-gui-mobile-dev/target/*-jar-with-dependencies.jar
    "$MVN" -B -q -pl forge-gui-mobile-dev -am -DskipTests package || die "Build failed"

    jars=(forge-gui-mobile-dev/target/*-jar-with-dependencies.jar)
    [[ -f "${jars[0]}" ]] || die "The build made no jar"

    # -------------------------------------------------------- assemble ---
    say "Assembling ${BUILD_DIR}"
    mkdir -p "${BUILD_DIR}/res/cardsfolder"
    cp "${jars[0]}" "${BUILD_DIR}/forge.jar"
    rsync -a --delete "${WORK_DIR}/jre/" "${BUILD_DIR}/jre/"
    rsync -a --delete --exclude='/cardsfolder/' --exclude='*.xcf' forge-gui/res/ "${BUILD_DIR}/res/"
    # One zip loads faster than 30,000 small files, and copies much faster.
    rm -f "${BUILD_DIR}/res/cardsfolder/cardsfolder.zip"
    (cd forge-gui/res/cardsfolder && zip -q -1 -r -X "${BUILD_DIR}/res/cardsfolder/cardsfolder.zip" . -x '*.zip')
    cp LICENSE "${BUILD_DIR}/LICENSE.txt"
    cp AppIcon.png "${BUILD_DIR}/icon.png"

    # Launcher Steam points at.
    cat > "${BUILD_DIR}/${GAME_NAME}.sh" <<'EOF'
#!/usr/bin/env bash
# Forge launcher (add this file to Steam as a Non-Steam Game).
cd "$(dirname "$(readlink -f "$0")")" || exit 1
exec ./jre/bin/java -Xmx4096m -Dfile.encoding=UTF-8 -Dio.netty.tryReflectionSetAccessible=true \
    -jar forge.jar fullscreen "$@"
EOF
    chmod +x "${BUILD_DIR}/${GAME_NAME}.sh"
fi

say "Build contents:"
du -sh "${BUILD_DIR}"/*

if [[ "$BUILD_ONLY" == 1 ]]; then
    # A .tar.gz keeps the Linux "executable" permissions, even when it passes
    # through a Windows PC on the way to the Deck (just don't unpack it there).
    ARCHIVE="${WORK_DIR}/${GAME_NAME}.tar.gz"
    tar -czf "$ARCHIVE" -C "${WORK_DIR}/build" "$GAME_NAME"
    say "Done! Archive: ${ARCHIVE}"
    echo "Copy it to the Deck and unpack it in /home/deck/Games/."
    exit 0
fi

# ---------------------------------------------------------- connection ---
# 'steamdeck' may only resolve as 'steamdeck.local' (mDNS) on some networks.
if ! getent hosts "$DECK_HOST" >/dev/null 2>&1 && getent hosts "${DECK_HOST}.local" >/dev/null 2>&1; then
    DECK_HOST="${DECK_HOST}.local"
fi
getent hosts "$DECK_HOST" >/dev/null 2>&1 || say "Warning: can't resolve '${DECK_HOST}' - trying anyway (pass the Deck's IP as an argument if this fails)"

TARGET="${DECK_USER}@${DECK_HOST}"
CTL_DIR="$(mktemp -d)"
CTL="${CTL_DIR}/ctl"
SSH_OPTS=(-o ControlPath="$CTL" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10)

cleanup() {
    ssh "${SSH_OPTS[@]}" -O exit "$TARGET" >/dev/null 2>&1 || true
    rm -rf "$CTL_DIR"
}
trap cleanup EXIT

say "Connecting to ${TARGET}"
# Use an SSH key silently if one is set up; otherwise ask for the password once
# and reuse the connection for everything below.
if ssh "${SSH_OPTS[@]}" -o BatchMode=yes -o ControlMaster=yes -o ControlPersist=120 -fN "$TARGET" 2>/dev/null; then
    say "Logged in with SSH key"
else
    read -r -s -p "Password for ${TARGET}: " DECK_PASS
    echo
    ASKPASS="${CTL_DIR}/askpass.sh"
    printf '#!/bin/sh\nprintf "%%s\\n" "$DECK_PASS"\n' > "$ASKPASS"
    chmod 700 "$ASKPASS"
    DECK_PASS="$DECK_PASS" SSH_ASKPASS="$ASKPASS" SSH_ASKPASS_REQUIRE=force DISPLAY="${DISPLAY:-:0}" \
        ssh "${SSH_OPTS[@]}" -o ControlMaster=yes -o ControlPersist=120 \
            -o PreferredAuthentications=password,keyboard-interactive -o NumberOfPasswordPrompts=1 \
            -fN "$TARGET" </dev/null \
        || die "Could not log in to ${TARGET}. Check the password, that SSH is enabled on the Deck (sudo systemctl enable --now sshd), and the host name/IP."
    unset DECK_PASS
    rm -f "$ASKPASS"
fi

# ------------------------------------------------------------- copy ---
say "Copying to ${TARGET}:${REMOTE_DIR}/ (about 500 MB the first time, then only what changed)"
ssh "${SSH_OPTS[@]}" "$TARGET" "mkdir -p '${REMOTE_DIR}'"
# --delete only affects this game's folder; the profile file holds custom data folders set in the game
rsync -az --delete --exclude='/forge.profile.properties' --info=progress2 \
    -e "ssh ${SSH_OPTS[*]}" "${BUILD_DIR}/" "${TARGET}:${REMOTE_DIR}/"

cat <<EOF

$(say "Done! Installed to ${REMOTE_DIR}")

Add it to Steam (once):
  1. On the Deck, switch to Desktop Mode and open Steam.
  2. Games -> "Add a Non-Steam Game to My Library..." -> Browse...
  3. Set the file type filter to "All Files", pick:
       ${REMOTE_DIR}/${GAME_NAME}.sh
  4. Add Selected Programs. Right-click it -> Properties to rename it "Forge"
     and set its icon (${REMOTE_DIR}/icon.png).
  5. Controller settings -> use the "Gamepad with Mouse Trackpad" layout: the
     sticks and buttons drive the game, the right trackpad is a mouse.
  6. Back in Gaming Mode it's under Library -> Non-Steam.

Controls are listed in docs/Steam-Deck-and-Bazzite-Install.md.
Re-run this script any time to push a new build - the Steam shortcut keeps working.
EOF
