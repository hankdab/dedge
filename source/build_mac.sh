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
  portable)
    appname='dedge.app'
    label='dedge'
    bundle='local.officeinputbridge.mac'
    identity='-'
    flags=()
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
    echo 'Unknown build kind; use preview, bundle-check, portable or release-stage.' >&2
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
<key>CFBundleShortVersionString</key><string>0.4.12</string>
<key>CFBundleVersion</key><string>52</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAudioCaptureUsageDescription</key><string>仅在两端都选择 Mac 共享系统声音时传送播放中的音频，不使用麦克风。</string>
<key>NSLocalNetworkUsageDescription</key><string>只连接已配对的 Windows 电脑，用于共享键鼠和两端明确开启的项目。</string>
</dict></plist>
PLIST
cp ../assets/dedge.icns "$app/Contents/Resources/dedge.icns"
# On macOS 26+ a flattened legacy icon can be inset on a second gray tile.
# Keep the full ICNS for older systems and add an Icon Composer rendition.
xcode_major=$(/usr/bin/xcodebuild -version 2>/dev/null | /usr/bin/awk '/^Xcode /{print int($2)}') || xcode_major=0
if (( ${xcode_major:-0} >= 26 )); then
  art="$out/$kind-icon-build"
  mkdir "$art"
  mkdir -p "$art/Dedge.icon/Assets" "$art/catalog"
  cp ../assets/dedge-master.png "$art/Dedge.icon/Assets/"
  cp ../assets/dedge-icon.json "$art/Dedge.icon/icon.json"
  /usr/bin/xcrun actool "$art/Dedge.icon" --compile "$art/catalog" --platform macosx \
    --minimum-deployment-target 13.0 --target-device mac --app-icon Dedge \
    --output-partial-info-plist "$art/icons.plist" --output-format human-readable-text --warnings --errors
  [[ "$(/usr/bin/plutil -extract CFBundleIconName raw "$art/icons.plist")" == Dedge ]]
  /usr/bin/install -m 0644 "$art/catalog/Assets.car" "$app/Contents/Resources/Assets.car"
  /usr/bin/plutil -insert CFBundleIconName -string Dedge "$app/Contents/Info.plist"
fi
cp ../LICENSE "$app/Contents/Resources/LICENSE"
if test "$kind" != preview; then
  cp bridge.py link_quality.py mac_transport.py session.py session_io.py role_lease.py reverse_input.py share_streams.py share_channel.py clipboard_image.py mac_media.py audio_stream.py file_bridge.py drop_batch.py "$app/Contents/Resources/"
  cp mac_runtime_check.py "$app/Contents/Resources/"
  runtime_flags=()
  if test "$kind" = bundle-check; then
    cp ../verification/embedded_session.py "$app/Contents/Resources/"
    runtime_flags+=(--fixture)
  fi
  python3 -I -B build_mac_runtime.py "$app" --identity="$identity" "${runtime_flags[@]}"
fi
exe="$app/Contents/MacOS/OfficeInputBridge"
sources=(MacApp.swift MacReturnCursor.swift MacPermissionGuide.swift MacSource.swift MacPlan.swift MacAddress.swift MacClipboard.swift MacMedia.swift MacAudio.swift MacFileDrag.swift MacFileFeedback.swift MacFileSession.swift)
compile=(/usr/bin/xcrun swiftc -O "${flags[@]}" -swift-version 5 -warnings-as-errors
         -framework AppKit -framework CoreGraphics -file-prefix-map "$PWD=." -debug-prefix-map "$PWD=.")
if [[ "$kind" = portable || "$kind" = release-stage ]]; then
  slices=()
  for arch in arm64 x86_64; do
    slice="$out/$appname-$arch"
    test ! -e "$slice" && test ! -L "$slice" || exit 1
    "${compile[@]}" -target "$arch-apple-macos13.0" "${sources[@]}" -o "$slice"
    slices+=("$slice")
  done
  /usr/bin/lipo -create "${slices[@]}" -output "$exe"
else
  "${compile[@]}" "${sources[@]}" -o "$exe"
fi
/usr/bin/codesign --sign "$identity" --force --options runtime --timestamp=none --identifier "$bundle" "$app"
/usr/bin/codesign --verify --deep --strict --all-architectures "$app"
/usr/bin/plutil -lint "$app/Contents/Info.plist"
if test "$kind" != preview; then
  "$exe" --runtime-self-test
fi
"$exe" --ui-self-test
