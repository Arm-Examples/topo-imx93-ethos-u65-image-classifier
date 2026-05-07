#!/usr/bin/env bash
set -euo pipefail

mkdir -p /workspace/executorch /workspace/build /ccache

if [ -z "$(ls -A /workspace/executorch 2>/dev/null)" ]; then
    rsync -a --delete /opt/executorch/ /workspace/executorch/
fi

cd /workspace/executorch

exec "$@"
