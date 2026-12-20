#!/bin/sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
output_dir=${1:-"$repo_root/dist"}
package=geforce-now-4k-upscale
version=0.1.0
build_dir=$(mktemp -d)
trap 'rm -rf "$build_dir"' EXIT
stage="$build_dir/$package"

mkdir -p "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/share/doc/$package"
install -m 0755 "$repo_root/geforce_now_4k_upscale.py" "$stage/usr/bin/$package"
install -m 0644 "$repo_root/README.md" "$stage/usr/share/doc/$package/README.md"

cat > "$stage/DEBIAN/control" <<EOF
Package: $package
Version: $version
Section: utils
Priority: optional
Architecture: all
Maintainer: tom20bg
Depends: python3, libx11-6, libxrender1, libxcomposite1
Homepage: https://github.com/tom20bg/geforce-now-4k-upscale
Description: upscaling local d’une fenêtre GeForce NOW sous X11
 Capture et réaffiche une fenêtre X11 en 3840×2160 avec XRender.
 .
 Ce prototype ne force pas GeForce NOW à diffuser du 4K et n’ajoute pas de détail.
EOF

mkdir -p "$output_dir"
output_file="$output_dir/${package}_${version}_all.deb"
rm -f "$output_file"
dpkg-deb --build --root-owner-group "$stage" "$output_file"
printf '%s\n' "$output_file"
