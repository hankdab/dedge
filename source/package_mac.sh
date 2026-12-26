#!/bin/zsh
# Produce a standalone, ad-hoc signed DMG. No installation, network, or notarization.
set -euo pipefail
cd "${0:A:h:h}"
out="${OFFICEBRIDGE_OUT:-$PWD/dist/mac-package}"
if [[ -e "$out" || -L "$out" ]]; then
  echo 'Choose a fresh OFFICEBRIDGE_OUT directory for the package.' >&2
  exit 1
fi
mkdir -p "$out/image"
out="${out:A}"
OFFICEBRIDGE_OUT="$out/build" DEDGE_BUILD_KIND=portable /bin/zsh source/build_mac.sh
app="$out/image/dedge.app"
/usr/bin/ditto "$out/build/dedge.app" "$app"
python3 -I -B verification/check_mac_runtime.py "$app"
version=$(/usr/bin/plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")
image="$out/dedge-$version-macOS-universal.dmg"
cp INSTALL.txt "$out/image/安装与配对.txt"
ln -s /Applications "$out/image/Applications"
cp assets/dedge.icns "$out/image/.VolumeIcon.icns"
/usr/bin/SetFile -a C "$out/image"
/usr/bin/hdiutil create -quiet -format UDZO -fs HFS+ -volname "dedge $version" \
  -srcfolder "$out/image" "$image"
/usr/bin/hdiutil verify -quiet "$image"
/usr/bin/shasum -a 256 "$image"
