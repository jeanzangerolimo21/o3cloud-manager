#!/bin/sh
# Runs only the private Python runtime bundled with the pfSense package.
set -eu
root=/usr/local/libexec/o3cloudcentral
config=/usr/local/etc/o3cloudcentral/gateway.json
exec /usr/bin/env -i \
  PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/bin \
  HOME=/nonexistent \
  PYTHONHOME="$root/runtime" \
  PYTHONPATH="$root/app:$root/runtime/lib/python3.12/site-packages" \
  LD_LIBRARY_PATH="$root/runtime/lib" \
  PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
  O3CENTRAL_GATEWAY_CONFIG="$config" \
  "$root/runtime/bin/python3.12" -B "$root/app/o3central_gateway.py" "$@"
