#!/bin/sh
# Build step: download the MT5 program files from the private release
# TheJazzDev/mt5-vendor (tag mt5-build-v1), join the parts and check the hash.
# Needs MT5_VENDOR_TOKEN: a fine-grained GitHub token, Contents read-only on
# that one repository only. The file is split in 30 MB parts because large
# uploads from the dev machine stall; make-vendor.sh + the steps in README.md
# publish a new build.
set -eu

: "${MT5_VENDOR_TOKEN:?set MT5_VENDOR_TOKEN on the Railway service (read-only token for TheJazzDev/mt5-vendor)}"
REPO=TheJazzDev/mt5-vendor
ASSETS="890732472 890733198 890734010 890736070"   # mt5.tar.gz.part-aa .. part-ad, in order
SHA256=c742695c42c194ef084b943dc1f265b66fd78bfb187eead3374350d6dcbdd18b

: > /tmp/mt5.tar.gz
for id in $ASSETS; do
  wget -q --tries=5 --header "Authorization: Bearer $MT5_VENDOR_TOKEN" \
       --header "Accept: application/octet-stream" \
       -O /tmp/part "https://api.github.com/repos/$REPO/releases/assets/$id"
  cat /tmp/part >> /tmp/mt5.tar.gz
done
rm -f /tmp/part
echo "$SHA256  /tmp/mt5.tar.gz" | sha256sum -c -
echo "MT5 program files downloaded"
