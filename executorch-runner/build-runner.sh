#!/usr/bin/env bash
set -euo pipefail

runner_output_dir="${1:-/workspace/runner-output}"
patch_root="${PATCH_ROOT:-/workspace/patches}"

apply_patch_file() {
    local target_dir="$1"
    local patch_file="$2"

    if patch --batch --dry-run --forward -d "${target_dir}" -p1 < "${patch_file}" >/dev/null; then
        patch --batch --forward -d "${target_dir}" -p1 < "${patch_file}"
        return
    fi

    if patch --batch --dry-run --reverse -d "${target_dir}" -p1 < "${patch_file}" >/dev/null; then
        echo "Patch already applied: ${patch_file}" >&2
        return
    fi

    echo "Patch cannot be applied cleanly: ${patch_file}" >&2
    return 1
}

apply_patch_dir() {
    local target_dir="$1"
    local patch_dir="$2"
    local patch_file
    local patch_files=("${patch_dir}"/*.patch)

    if [ ! -e "${patch_files[0]}" ]; then
        echo "No patches found in ${patch_dir}" >&2
        return 1
    fi

    for patch_file in "${patch_files[@]}"; do
        apply_patch_file "${target_dir}" "${patch_file}"
    done
}

mkdir -p /workspace/runner "${runner_output_dir}"
rsync -a --delete /opt/Executorch_runner_cm33/ /workspace/runner/

cd /workspace/runner

bash /workspace/runner/patches/apply_patches.sh

apply_patch_dir "/opt/mcuxsdk-root/mcuxsdk" "${patch_root}/mcuxdevs"
apply_patch_dir "/workspace/runner" "${patch_root}/runner"

rm -rf release

cmake --preset release
cmake --build release

cp -f "release/executorch_runner_cm33.elf" "${runner_output_dir}/"
