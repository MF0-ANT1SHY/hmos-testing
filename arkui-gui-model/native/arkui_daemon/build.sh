#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=${OHOS_ROOT:-/data2/syang75/openharmony-oniro}
for arch in "${@:-arm64}"; do
    case "$arch" in arm64|x86_64) ;; *) echo "expected arm64 or x86_64" >&2; exit 2;; esac
    mkdir -p "$here/build/$arch"
    (cd "$root/out/emulator_$arch" && python3 "$here/build.py" "$here" "$arch")
done
