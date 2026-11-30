#!/bin/sh
# Puts the outside libraries AI Tatsuki's 3D model needs into desk/vendor (kept out of git: their number tables trip the
# commit hook's location check). Run once on a new Mac:  bash desk/vendor_fetch.sh
# three.js 0.187.0 (MIT) and @pixiv/three-vrm 3.5.5 (MIT), from the npm registry.
set -e
cd "$(dirname "$0")"
T=$(mktemp -d)
curl -sL -o "$T/three.tgz" https://registry.npmjs.org/three/-/three-0.187.0.tgz
curl -sL -o "$T/vrm.tgz" https://registry.npmjs.org/@pixiv/three-vrm/-/three-vrm-3.5.5.tgz
mkdir -p "$T/three" "$T/vrm"
tar -xzf "$T/three.tgz" -C "$T/three"
tar -xzf "$T/vrm.tgz" -C "$T/vrm"
mkdir -p vendor/three/addons/loaders vendor/three/addons/utils vendor/three-vrm
cp "$T/three/package/build/three.module.js" "$T/three/package/build/three.core.js" "$T/three/package/LICENSE" vendor/three/
cp "$T/three/package/examples/jsm/loaders/GLTFLoader.js" vendor/three/addons/loaders/
cp "$T/three/package/examples/jsm/utils/BufferGeometryUtils.js" "$T/three/package/examples/jsm/utils/SkeletonUtils.js" vendor/three/addons/utils/
cp "$T/vrm/package/lib/three-vrm.module.min.js" vendor/three-vrm/
rm -rf "$T"
echo "desk/vendor is ready"
