#!/bin/zsh
set -euo pipefail
[[ $# == 1 && ! -e "$1" && ! -L "$1" ]] || { echo 'Pass a new output directory.' >&2; exit 2; }
src="${0:A:h}"
out="${1:A}"
/usr/bin/xcrun swift -warnings-as-errors "$src/MakeDedgeIcon.swift" "$src/../assets/dedge-master.png" "$out"
/usr/bin/iconutil --convert icns --output "$out/dedge.icns" "$out/dedge.iconset"
