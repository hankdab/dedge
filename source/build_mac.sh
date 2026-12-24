#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
kind=${DEDGE_BUILD_KIND:-preview}
case "$kind" in
  preview)
    appname='dedge-preview.app'
    label='dedge 离线预览'
    bundle='local.dedge.preview'
    identity='-'
    flags=(-D DEDGE_PREVIEW)
    ;;
  release-stage)
    appname='OfficeInputBridge.app'
    label='dedge'
    bundle='local.officeinputbridge.mac'
    identity=${DEDGE_SIGN_IDENTITY:-}
    if test -z "$identity" || test "$identity" = '-'; then
      echo 'Release staging requires DEDGE_SIGN_IDENTITY; refusing ad-hoc signing.' >&2
      exit 2
    fi
    flags=()
    ;;
  *)
    echo 'Unknown build kind; use preview or release-stage.' >&2
    exit 2
    ;;
esac
out="${OFFICEBRIDGE_OUT:-$(pwd)/../dist/$kind}"
app="$out/$appname"
if test -e "$app" || test -L "$app"; then
  echo 'Bundle already exists. Choose a new candidate destination.' >&2
  exit 1
fi
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleName</key><string>$label</string>
<key>CFBundleDisplayName</key><string>$label</string>
<key>CFBundleIdentifier</key><string>$bundle</string>
<key>CFBundleExecutable</key><string>OfficeInputBridge</string>
<key>CFBundleShortVersionString</key><string>0.3.2</string>
<key>CFBundleVersion</key><string>32</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSLocalNetworkUsageDescription</key><string>只连接指定的配对办公网 Windows 电脑，用于共享键鼠。</string>
</dict></plist>
PLIST
if test "$kind" = release-stage; then
  cp bridge.py link_quality.py mac_transport.py "$app/Contents/Resources/"
fi
/usr/bin/xcrun swiftc -O "${flags[@]}" -swift-version 5 -framework AppKit -framework CoreGraphics MacApp.swift -o "$app/Contents/MacOS/OfficeInputBridge"
/usr/bin/codesign --sign "$identity" --force --timestamp=none --identifier "$bundle" "$app"
/usr/bin/codesign --verify --strict "$app"
/usr/bin/plutil -lint "$app/Contents/Info.plist"
"$app/Contents/MacOS/OfficeInputBridge" --ui-self-test
