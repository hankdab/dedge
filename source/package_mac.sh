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
# The Finder flag on a staging folder does not propagate to the HFS+ root.
# Set it on the writable volume, then check the *compressed* image read-only.
check_volume() {
  local disk="$1" mode="$2" point="$out/mounted"
  mkdir "$point"
  /usr/bin/hdiutil attach -quiet -nobrowse -noautoopen "$mode" -mountpoint "$point" "$disk"
  {
    if [[ "$mode" == -readwrite ]]; then
      /usr/bin/SetFile -a C "$point"
    fi
    [[ "$(/usr/bin/GetFileInfo -aC "$point")" == 1 ]]
    cmp assets/dedge.icns "$point/.VolumeIcon.icns"
    cmp assets/dedge.icns "$point/dedge.app/Contents/Resources/dedge.icns"
    cmp INSTALL.txt "$point/安装与配对.txt"
    [[ "$(readlink "$point/Applications")" == /Applications ]]
    /usr/bin/codesign --verify --deep --strict --all-architectures "$point/dedge.app"
  } always {
    /usr/bin/hdiutil detach -quiet "$point"
    if [[ -d "$point" ]]; then rmdir "$point"; fi
  }
}
writable="$out/build/volume.dmg"
/usr/bin/hdiutil create -quiet -format UDRW -fs HFS+ -volname "dedge $version" \
  -srcfolder "$out/image" "$writable"
check_volume "$writable" -readwrite
/usr/bin/hdiutil convert -quiet "$writable" -format UDZO -o "$image"
/usr/bin/hdiutil verify -quiet "$image"
check_volume "$image" -readonly
/usr/bin/shasum -a 256 "$image"
