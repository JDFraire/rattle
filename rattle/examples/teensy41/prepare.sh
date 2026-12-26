#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Optional Linux x86_64 setup. Read the pinned community build sources before use.
set -euo pipefail
case "${1:-}" in
  firmware|proof|bare|bare-proof) ;;
  *) echo "Usage: bash prepare.sh firmware|proof|bare|bare-proof" >&2; exit 2 ;;
esac
mkdir -p .sdk
cd .sdk
fetch() {
  local name=$1 url=$2 sha=$3
  if [[ ! -f "$name" ]]; then
    curl -fLsS --proto '=https' --retry 2 "$url" -o "$name.part"
    mv "$name.part" "$name"
  fi
  echo "$sha  $name" | sha256sum -c -
}
if [[ "$1" == firmware || "$1" == proof ]]; then
  base=https://www.pjrc.com/teensy/td_162
  fetch core.tar.zst "$base/teensy-package-1.62.0.tar.zst" 472d0a66708e366bf447c7870032edc549a496d671d651d51e2d3c3f28baffb9
  fetch arm.tar.zst "$base/teensy-compile-15.2.1-linux_x86_64.tar.zst" aebbfa9a5d0666f43478446459382aa150b1a42a565b16ccd3367a0570fee650
  tar xf core.tar.zst
  tar xf arm.tar.zst
fi
fetch rt.tgz https://github.com/oh-meh/rattle-unofficial-build/releases/download/3237c14-1/rattle-3237c14-x86_64-linux.tar.gz 4d1c2af7b9edb14b70ed5a2db8db6e2b75b8c9723425e0686201b0b14277f7ad
tar xzf rt.tgz
if [[ "$1" == proof || "$1" == bare-proof ]]; then
  fetch source.tgz https://codeload.github.com/anthropics/rattle/tar.gz/3237c1496bb7566637d2bacf51c67d8c984d4e56 4e5d430bc3da0ac290af65d97899923e08cb2941e95258d198666c8b752446f0
  fetch cache.tgz https://github.com/suryarajendhran/rattle-builds/releases/download/rattle-3237c1496/checked.tar.gz 5e7eba556b6e8ea40790132df99c77328b25a58ea0beb02f2bbf1f9613d0f785
  mkdir -p upstream proofs
  tar xzf source.tgz -C upstream --strip-components=1
  # Extract only the two Bazel outputs this proof uses.
  tar xzf cache.tgz checked/9d53cd5aabe30090fe7d611a1c0bbbe40a5eea3f1f5de26c6bed80554663c399.tar checked/ee5ceae95479afadbdb2a790ca0670ed6c9afebe6ee48aea686eb71ecf4a52d2.tar
  tar xf checked/9d53cd5aabe30090fe7d611a1c0bbbe40a5eea3f1f5de26c6bed80554663c399.tar -C proofs
  tar xf checked/ee5ceae95479afadbdb2a790ca0670ed6c9afebe6ee48aea686eb71ecf4a52d2.tar -C proofs
  test -s proofs/library/core/core.contracts
  test -d proofs/bazel/checked_logic
fi
