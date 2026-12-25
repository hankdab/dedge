#!/bin/zsh
set -euo pipefail
export MACOSX_DEPLOYMENT_TARGET=13.0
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
  bundle-check)
    appname='dedge-bundle-check.app'
    label='dedge 离线组件验证'
    bundle='local.dedge.bundlecheck'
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
    echo 'Unknown build kind; use preview, bundle-check or release-stage.' >&2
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
<key>CFBundleIconFile</key><string>dedge.icns</string>
<key>CFBundleIdentifier</key><string>$bundle</string>
<key>CFBundleExecutable</key><string>OfficeInputBridge</string>
<key>CFBundleShortVersionString</key><string>0.4.1</string>
<key>CFBundleVersion</key><string>41</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAudioCaptureUsageDescription</key><string>仅在两端都选择 Mac 共享系统声音时传送播放中的音频，不使用麦克风。</string>
<key>NSLocalNetworkUsageDescription</key><string>只连接已配对的 Windows 电脑，用于共享键鼠和两端明确开启的项目。</string>
</dict></plist>
PLIST
iconset="$out/$appname.iconset"
test ! -e "$iconset" && test ! -L "$iconset" || exit 1
/usr/bin/xcrun swift MakeDedgeIcon.swift "$iconset"
/usr/bin/iconutil --convert icns --output "$app/Contents/Resources/dedge.icns" "$iconset"
cp ../LICENSE "$app/Contents/Resources/LICENSE"
if test "$kind" = release-stage || test "$kind" = bundle-check; then
  cp bridge.py link_quality.py mac_transport.py session.py session_io.py role_lease.py reverse_input.py share_streams.py share_channel.py clipboard_image.py mac_media.py audio_stream.py file_bridge.py drop_batch.py "$app/Contents/Resources/"
fi
/usr/bin/xcrun swiftc -O "${flags[@]}" -swift-version 5 -framework AppKit -framework CoreGraphics MacApp.swift MacPermissionGuide.swift MacSource.swift MacPlan.swift MacAddress.swift MacClipboard.swift MacMedia.swift MacAudio.swift MacFileDrag.swift MacFileFeedback.swift MacFileSession.swift -o "$app/Contents/MacOS/OfficeInputBridge"
/usr/bin/codesign --sign "$identity" --force --timestamp=none --identifier "$bundle" "$app"
/usr/bin/codesign --verify --strict "$app"
/usr/bin/plutil -lint "$app/Contents/Info.plist"
"$app/Contents/MacOS/OfficeInputBridge" --ui-self-test
