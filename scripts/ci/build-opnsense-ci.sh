#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:?Usage: $0 <opnsense-version> (e.g. 26.1 or 26.7)}"
API_PORT="${API_PORT:-8443}"
WORKDIR="${WORKDIR:-./opnsense-ci-${VERSION}}"
UFS2TOOL="${UFS2TOOL:-UFS2Tool}"
mkdir -p "$WORKDIR"

UFS2TOOL_VERSION="${UFS2TOOL_VERSION:-v4.1}"

ensure_ufs2tool() {
  if [[ -n "${UFS2TOOL:-}" && -x "$UFS2TOOL" ]]; then
    return 0
  elif command -v UFS2Tool >/dev/null 2>&1; then
    UFS2TOOL="$(command -v UFS2Tool)"
    return 0
  fi

  local os arch pkg_name tool_dir url zip_path
  case "$(uname -s)" in
    Linux)  os="linux" ;;
    Darwin) os="osx" ;;
    *)      echo "Unsupported OS for UFS2Tool: $(uname -s)" >&2; exit 1 ;;
  esac

  case "$(uname -m)" in
    x86_64|amd64)  arch="x64" ;;
    aarch64|arm64) arch="arm64" ;;
    *)             echo "Unsupported arch for UFS2Tool: $(uname -m)" >&2; exit 1 ;;
  esac

  pkg_name="${os}-${arch}-selfcontained"
  tool_dir="${WORKDIR}/tools/${pkg_name}"
  UFS2TOOL="${tool_dir}/UFS2Tool"

  if [[ ! -x "$UFS2TOOL" ]]; then
    mkdir -p "$tool_dir"
    url="https://github.com/SvenGDK/UFS2Tool/releases/download/${UFS2TOOL_VERSION}/${pkg_name}.zip"
    zip_path="${WORKDIR}/${pkg_name}.zip"
    echo "Downloading UFS2Tool (${pkg_name}, ${UFS2TOOL_VERSION})..."
    curl -fL "$url" -o "$zip_path"
    unzip -oq "$zip_path" -d "$tool_dir"
    rm -f "$zip_path"

    # Handle zips that extract into a nested subfolder
    if [[ ! -f "$UFS2TOOL" && -f "${tool_dir}/${pkg_name}/UFS2Tool" ]]; then
      UFS2TOOL="${tool_dir}/${pkg_name}/UFS2Tool"
    fi
    chmod +x "$UFS2TOOL"
    if [[ "$os" == "osx" ]]; then
      xattr -dr com.apple.quarantine "$tool_dir" 2>/dev/null || true
    fi
  fi
}

ensure_ufs2tool

# 1. Download arbitrary version (cached as clean base image)
IMG_BASE="$WORKDIR/opnsense-${VERSION}-base.img"
if [[ ! -f "$IMG_BASE" ]]; then
  BASE_URL="https://pkg.opnsense.org/releases/${VERSION}"
  IMG_NAME=""
  for NAME in "OPNsense-${VERSION}-nano-amd64.img.bz2" "OPNsense-${VERSION}-OpenSSL-nano-amd64.img.bz2"; do
    if curl -fsI "${BASE_URL}/${NAME}" >/dev/null 2>&1; then
      IMG_NAME="$NAME"
      break
    fi
  done
  if [[ -z "$IMG_NAME" ]]; then
    VERSION_RE="${VERSION//./\\.}"
    IMG_NAME="$(
      curl -fsSL "${BASE_URL}/" \
        | grep -Eo "OPNsense-${VERSION_RE}(\.[0-9]+)*(-OpenSSL)?-nano-amd64\.img\.bz2" \
        | sort -V | tail -n 1 || true
    )"
  fi
  if [[ -z "$IMG_NAME" ]]; then
    echo "Image not found for version ${VERSION} at ${BASE_URL}/" >&2
    exit 1
  fi
  echo "Downloading ${IMG_NAME}..."
  curl -fL "${BASE_URL}/${IMG_NAME}" | bunzip2 > "$IMG_BASE"
fi

# 2. Generate config.xml with API credentials
API_KEY="${API_KEY:-ci_test_key}"
API_SECRET="${API_SECRET:-ci_test_secret}"
if [[ -z "${API_SECRET_HASH:-}" ]]; then
  if command -v htpasswd >/dev/null 2>&1; then
    API_SECRET_HASH="$(htpasswd -bnBC 10 "" "$API_SECRET" | tr -d ':\n')"
  elif python3 -c 'import bcrypt' >/dev/null 2>&1; then
    API_SECRET_HASH="$(
      python3 - "$API_SECRET" <<'PY'
import bcrypt
import sys

hashed = bcrypt.hashpw(sys.argv[1].encode(), bcrypt.gensalt()).decode()
print(hashed.replace("$2b$", "$2y$", 1))
PY
    )"
  else
    echo "API_SECRET_HASH is not set and neither htpasswd nor python3-bcrypt is available." >&2
    exit 1
  fi
fi

cat > "$WORKDIR/config.xml" <<EOF
<?xml version="1.0"?>
<opnsense>
  <system>
    <hostname>opnsense-ci</hostname>
    <domain>local</domain>
    <webgui>
      <protocol>https</protocol>
      <port>443</port>
      <nodnsrebindcheck>1</nodnsrebindcheck>
      <nohttpreferercheck>1</nohttpreferercheck>
    </webgui>
    <group>
      <name>admins</name>
      <description>System Administrators</description>
      <scope>system</scope>
      <gid>1999</gid>
      <member>0</member>
      <priv>page-all</priv>
    </group>
    <user>
      <name>root</name>
      <uid>0</uid>
      <scope>system</scope>
      <groupname>admins</groupname>
      <password>\$2y\$10\$o.aP/K.g1g1g1g1g1g1g1uOPNsenseDefaultHash</password>
      <apikeys>${API_KEY}|${API_SECRET_HASH}</apikeys>
    </user>
  </system>
  <interfaces>
    <lan>
      <if>vtnet0</if>
      <enable>1</enable>
      <ipaddr>10.0.2.15</ipaddr>
      <subnet>24</subnet>
      <ipaddrv6>fd00::2</ipaddrv6>
      <subnetv6>64</subnetv6>
    </lan>
  </interfaces>
  <filter>
    <rule>
      <type>pass</type>
      <interface>lan</interface>
      <ipprotocol>inet46</ipprotocol>
      <protocol>tcp</protocol>
      <source><any/></source>
      <destination><address>lanip</address><port>443</port></destination>
    </rule>
  </filter>
</opnsense>
EOF

# 3. Clone base image and inject config.xml directly via UFS2Tool
IMG_SEEDED="$WORKDIR/opnsense-${VERSION}-seeded.img"
if [[ "$(uname -s)" == "Darwin" ]]; then
  cp -c "$IMG_BASE" "$IMG_SEEDED" 2>/dev/null || cp "$IMG_BASE" "$IMG_SEEDED"
else
  cp --reflink=auto "$IMG_BASE" "$IMG_SEEDED"
fi

"$UFS2TOOL" replace "$IMG_SEEDED" /conf/config.xml "$WORKDIR/config.xml" 2>/dev/null \
  || "$UFS2TOOL" add "$IMG_SEEDED" /conf/config.xml "$WORKDIR/config.xml"

# 4. Select hardware acceleration (macOS x86_64 HVF, Linux KVM, or software TCG)
ACCEL_ARGS=(-accel tcg)
if [[ "$(uname -s)" == "Darwin" && "$(uname -m)" == "x86_64" ]]; then
  ACCEL_ARGS=(-accel hvf -cpu host)
elif [[ "$(uname -s)" == "Linux" && -w /dev/kvm ]]; then
  ACCEL_ARGS=(-accel kvm -cpu host)
fi

# 5. Boot seeded image in background and log serial console via stdio redirection
qemu-system-x86_64 "${ACCEL_ARGS[@]}" -m 2048 -smp 2 -display none \
  -serial stdio \
  -drive "file=$IMG_SEEDED,format=raw,if=virtio" \
  -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:${API_PORT}-:443" \
  -device virtio-net-pci,netdev=net0 \
  > "$WORKDIR/console.log" 2>&1 < /dev/null &

# 6. Wait for live API readiness (require HTTP 2xx so 401/403 JSON errors don't match)
echo "Waiting for API on https://127.0.0.1:${API_PORT} (log: $WORKDIR/console.log)..."
for _ in $(seq 1 90); do
  if curl -4skf -u "${API_KEY}:${API_SECRET}" "https://127.0.0.1:${API_PORT}/api/core/firmware/status" | grep -q '"status"'; then
    echo "OPNsense ${VERSION} ready at https://127.0.0.1:${API_PORT}"
    exit 0
  fi
  sleep 2
done

echo "API failed to come up. Check $WORKDIR/console.log" >&2
exit 1
