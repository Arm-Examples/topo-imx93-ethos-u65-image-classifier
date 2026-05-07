#!/usr/bin/env python3
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


DEFAULT_BOOT_DTB = "/run/media/boot-mmcblk1p1/imx93-11x11-frdm.dtb"


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Fetch the live FRDM i.MX 93 device tree, apply the memory "
            "reservation changes required by this template, install the "
            "patched DTB, and ask before changing the board, syncing, and "
            "rebooting."
        )
    )
    parser.add_argument("target", help="SSH target, for example root@192.0.2.10")
    parser.add_argument(
        "--boot-dtb",
        default=DEFAULT_BOOT_DTB,
        help=f"target boot DTB path (default: {DEFAULT_BOOT_DTB})",
    )
    return parser.parse_args()


def confirm(prompt):
    reply = input(f"{prompt} [y/N] ").strip()
    return reply in {"y", "Y", "yes", "YES"}


def require_command(command):
    if shutil.which(command) is None:
        raise SystemExit(f"Missing required command: {command}")


def run(command, **kwargs):
    subprocess.run(command, check=True, **kwargs)


def capture(command):
    return subprocess.run(command, check=True, stdout=subprocess.PIPE).stdout


def line_indent(line):
    return line[: len(line) - len(line.lstrip())]


def brace_delta(line):
    in_string = False
    escaped = False
    opens = 0
    closes = 0

    for char in line:
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if char == "{":
            opens += 1
        elif char == "}":
            closes += 1

    return opens - closes


def find_node(lines, name, start=0, end=None):
    if end is None:
        end = len(lines)

    depth = 0
    pattern = re.compile(
        r"^\s*(?:[A-Za-z0-9_,-]+:\s*)?" + re.escape(name) + r"\s*\{",
        re.IGNORECASE,
    )

    for index in range(start, end):
        if pattern.search(lines[index]):
            node_depth = depth + brace_delta(lines[index])
            for close in range(index + 1, end):
                node_depth += brace_delta(lines[close])
                if node_depth == depth:
                    return index, close
            raise SystemExit(f"Could not find end of node: {name}")
        depth += brace_delta(lines[index])

    return None


def find_property(lines, node_start, node_end, prop):
    pattern = re.compile(r"^\s*" + re.escape(prop) + r"\b")
    for index in range(node_start + 1, node_end):
        if pattern.search(lines[index]):
            return index
    return None


def insert_property(lines, node_start, node_end, text):
    indent = line_indent(lines[node_start]) + "\t"
    lines.insert(node_start + 1, f"{indent}{text}\n")
    return node_end + 1


def set_property(lines, node_start, node_end, prop, text):
    indent = line_indent(lines[node_start]) + "\t"
    index = find_property(lines, node_start, node_end, prop)
    if index is None:
        lines.insert(node_start + 1, f"{indent}{text}\n")
        return node_end + 1

    lines[index] = f"{indent}{text}\n"
    return node_end


def patch_dts(source, destination):
    lines = source.read_text().splitlines(keepends=True)

    remoteproc = find_node(lines, "remoteproc-cm33")
    if not remoteproc:
        raise SystemExit("Could not find remoteproc-cm33 node in live device tree")
    remoteproc_start, remoteproc_end = remoteproc
    if find_property(lines, remoteproc_start, remoteproc_end, "power-domains") is None:
        remoteproc_end = insert_property(
            lines, remoteproc_start, remoteproc_end, "power-domains = <0x61>;"
        )

    reserved = find_node(lines, "reserved-memory")
    if not reserved:
        raise SystemExit("Could not find reserved-memory node in live device tree")
    reserved_start, reserved_end = reserved

    ethosu = find_node(lines, "ethosu_region@A8000000", reserved_start + 1, reserved_end)
    if not ethosu:
        raise SystemExit("Could not find ethosu_region@A8000000 node in live device tree")
    ethosu_start, ethosu_end = ethosu

    index = ethosu_start + 1
    while index < ethosu_end:
        if re.match(r"^\s*reusable\s*;", lines[index]):
            del lines[index]
            ethosu_end -= 1
            reserved_end -= 1
            continue
        index += 1

    if find_property(lines, ethosu_start, ethosu_end, "no-map") is None:
        ethosu_end = insert_property(lines, ethosu_start, ethosu_end, "no-map;")
        reserved_end += 1

    original_end = ethosu_end
    ethosu_end = set_property(
        lines,
        ethosu_start,
        ethosu_end,
        "compatible",
        'compatible = "shared-dma-pool";',
    )
    reserved_end += ethosu_end - original_end

    original_end = ethosu_end
    ethosu_end = set_property(
        lines,
        ethosu_start,
        ethosu_end,
        "reg",
        "reg = <0x00 0xa8000000 0x00 0x8000000>;",
    )
    reserved_end += ethosu_end - original_end

    original_end = ethosu_end
    ethosu_end = set_property(
        lines, ethosu_start, ethosu_end, "phandle", "phandle = <0x60>;"
    )
    reserved_end += ethosu_end - original_end

    model = find_node(lines, "model@c0000000", reserved_start + 1, reserved_end)
    if not model:
        indent = line_indent(lines[reserved_start]) + "\t"
        block = [
            f"\n{indent}model@c0000000 {{\n",
            f"{indent}\treg = <0x00 0xc0000000 0x00 0x400000>;\n",
            f"{indent}\tno-map;\n",
            f"{indent}}};\n",
        ]
        lines[reserved_end:reserved_end] = block
    else:
        model_start, model_end = model
        original_end = model_end
        model_end = set_property(
            lines,
            model_start,
            model_end,
            "reg",
            "reg = <0x00 0xc0000000 0x00 0x400000>;",
        )
        reserved_end += model_end - original_end

        if find_property(lines, model_start, model_end, "no-map") is None:
            insert_property(lines, model_start, model_end, "no-map;")

    chosen = find_node(lines, "chosen")
    if not chosen:
        raise SystemExit("Could not find chosen node in live device tree")
    chosen_start, chosen_end = chosen
    bootargs_index = find_property(lines, chosen_start, chosen_end, "bootargs")
    if bootargs_index is None:
        insert_property(lines, chosen_start, chosen_end, 'bootargs = "iomem=relaxed";')
    else:
        bootargs_line = lines[bootargs_index]
        if "iomem=relaxed" not in bootargs_line:
            match = re.search(r'bootargs\s*=\s*"([^"]*)"\s*;', bootargs_line)
            if not match:
                raise SystemExit("Could not parse chosen.bootargs")
            updated = match.group(1).rstrip() + " iomem=relaxed"
            lines[bootargs_index] = (
                bootargs_line[: match.start(1)]
                + updated
                + bootargs_line[match.end(1) :]
            )

    destination.write_text("".join(lines))


def install_remote_dtb(target, boot_dtb, remote_dtb):
    remote_script = """\
set -eu
boot_dtb="$1"
remote_dtb="$2"
backup="${boot_dtb}.bak.$(date +%Y%m%d-%H%M%S)"

cp "$boot_dtb" "$backup"
cp "$remote_dtb" "$boot_dtb"
rm -f "$remote_dtb"
echo "Backup written to $backup"
"""
    run(
        ["ssh", target, "sh", "-s", "--", boot_dtb, remote_dtb],
        input=remote_script.encode(),
    )


def main():
    args = parse_args()

    for command in ("ssh", "scp", "dtc"):
        require_command(command)

    with tempfile.TemporaryDirectory() as workdir:
        workdir_path = Path(workdir)
        live_dtb = workdir_path / "live.dtb"
        live_dts = workdir_path / "live.dts"
        patched_dts = workdir_path / "patched.dts"
        patched_dtb = workdir_path / "patched.dtb"

        print(f"Fetching live device tree from {args.target}...")
        live_dtb.write_bytes(capture(["ssh", args.target, "cat /sys/firmware/fdt"]))

        print("Decompiling live device tree...")
        run(["dtc", "-I", "dtb", "-O", "dts", "-o", str(live_dts), str(live_dtb)])

        print("Applying required FRDM i.MX 93 NPU device-tree changes...")
        patch_dts(live_dts, patched_dts)

        print("Compiling patched device tree...")
        run(["dtc", "-I", "dts", "-O", "dtb", "-o", str(patched_dtb), str(patched_dts)])

        remote_dtb = f"/tmp/imx93-11x11-frdm.patched.{patched_dtb.stat().st_ino}.dtb"

        print()
        print("Patched DTB is ready locally. Target install path:")
        print(f"  {args.target}:{args.boot_dtb}")
        print()

        if not confirm("Change the board device tree now"):
            print("No board changes were made.")
            return

        print(f"Copying patched DTB to {args.target}:{remote_dtb}...")
        run(["scp", str(patched_dtb), f"{args.target}:{remote_dtb}"])

        print("Installing patched DTB and creating a timestamped backup...")
        install_remote_dtb(args.target, args.boot_dtb, remote_dtb)

        if confirm("Run sync on the board"):
            run(["ssh", args.target, "sync"])
        else:
            print(f"Skipped sync. Run 'ssh {args.target} sync' before rebooting.")

        if confirm("Reboot the board now"):
            run(["ssh", args.target, "reboot"])
        else:
            print(
                f"Skipped reboot. Reboot {args.target} when ready for the new "
                "device tree to take effect."
            )


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        command = " ".join(str(part) for part in error.cmd)
        print(f"Command failed ({error.returncode}): {command}", file=sys.stderr)
        raise SystemExit(error.returncode)
