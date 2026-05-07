#!/usr/bin/env bash
set -euo pipefail

runner_output_dir="${1:-/workspace/runner-output}"

mkdir -p /workspace/runner "${runner_output_dir}"
if [ -z "$(ls -A /workspace/runner 2>/dev/null)" ]; then
    rsync -a --delete /opt/Executorch_runner_cm33/ /workspace/runner/
fi

cd /workspace/runner

bash /workspace/runner/patches/apply_patches.sh
patch -d /workspace/runner -p1 < /usr/local/share/mv2-imx93-patches/runner/0001-mv2-image-input-and-topk-trace.patch

rm -rf release

cmake --preset release
cmake --build release

cp -f "release/executorch_runner_cm33.elf" "${runner_output_dir}/"
