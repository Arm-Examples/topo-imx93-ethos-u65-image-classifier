import mmap
import os
import re
import shutil
import subprocess
import struct
import time
from pathlib import Path

from flask import Flask, jsonify, render_template, request


app = Flask(__name__)

RPROC = Path(os.environ.get("RPROC", "/sys/class/remoteproc/remoteproc0"))
TRACE = Path(os.environ.get("TRACE", "/sys/kernel/debug/remoteproc/remoteproc0/trace0"))
FIRMWARE_NAME = os.environ.get("FIRMWARE_NAME", "executorch_runner_cm33.elf")
FIRMWARE_SOURCE = Path(os.environ.get("FIRMWARE_SOURCE", "/opt/mv2-imx93/executorch_runner_cm33.elf"))
FIRMWARE_DEST = Path(os.environ.get("FIRMWARE_DEST", f"/lib/firmware/{FIRMWARE_NAME}"))
PTE_SOURCE = Path(os.environ.get("PTE_SOURCE", "/opt/mv2-imx93/mv2_ethosu65_256.pte"))
PTE_ADDR = int(os.environ.get("PTE_ADDR", "0xC0000000"), 0)
INPUT_ADDR = int(os.environ.get("INPUT_ADDR", "0xC036D000"), 0)
INPUT_SIZE = int(os.environ.get("INPUT_SIZE", "602112"))
MODEL_REGION_SIZE = int(os.environ.get("MODEL_REGION_SIZE", "0x400000"), 0)
LABELS_SOURCE = Path(os.environ.get("LABELS_SOURCE", "/opt/mv2-imx93/imagenet_classes.txt"))
RUN_TIMEOUT_SECONDS = int(os.environ.get("RUN_TIMEOUT_SECONDS", "25"))
EXPECTED_MODEL_REG = bytes.fromhex("00000000c00000000000000000400000")
EXPECTED_ETHOSU_REG = bytes.fromhex("00000000a80000000000000008000000")
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")


CHECKS = [
    ("remoteproc running", "remoteproc_state=running"),
    ("Inference completed", "1 inferences finished"),
    ("Program completed", "Program complete, exiting"),
    ("Top-1 classification emitted", "CM33: top1 index="),
    ("Top-5 classification emitted", "CM33: top5 index="),
]


def write_text(path: Path, value: str) -> None:
    path.write_text(f"{value}\n")


def read_text(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except FileNotFoundError:
        return ""


def read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""


def check_prerequisites() -> dict:
    iomem = read_text(Path("/proc/iomem"))
    cmdline = read_text(Path("/proc/cmdline")).strip()
    pte_size = PTE_SOURCE.stat().st_size if PTE_SOURCE.exists() else 0

    checks = [
        {
            "label": "model reserved-memory node",
            "ok": Path("/proc/device-tree/reserved-memory/model@c0000000").exists(),
        },
        {
            "label": "model reg is 0xC0000000 size 4 MiB",
            "ok": read_bytes(Path("/proc/device-tree/reserved-memory/model@c0000000/reg"))
            == EXPECTED_MODEL_REG,
        },
        {
            "label": "model no-map",
            "ok": Path("/proc/device-tree/reserved-memory/model@c0000000/no-map").exists(),
        },
        {
            "label": "ethosu reg is 0xA8000000 size 128 MiB",
            "ok": read_bytes(Path("/proc/device-tree/reserved-memory/ethosu_region@A8000000/reg"))
            == EXPECTED_ETHOSU_REG,
        },
        {
            "label": "ethosu no-map",
            "ok": Path("/proc/device-tree/reserved-memory/ethosu_region@A8000000/no-map").exists(),
        },
        {
            "label": "model range reserved in iomem",
            "ok": "c0000000-c03fffff : reserved" in iomem.lower(),
        },
        {
            "label": "ethosu range reserved in iomem",
            "ok": "a8000000-afffffff : reserved" in iomem.lower(),
        },
        {
            "label": "ethosu device present",
            "ok": Path("/dev/ethosu0").exists(),
        },
        {
            "label": "devmem present",
            "ok": Path("/dev/mem").exists(),
        },
        {
            "label": "PTE present in image",
            "ok": PTE_SOURCE.exists(),
        },
        {
            "label": "CM33 ELF present in image",
            "ok": FIRMWARE_SOURCE.exists(),
        },
        {
            "label": "ImageNet labels present in image",
            "ok": LABELS_SOURCE.exists(),
        },
        {
            "label": "PTE does not overlap image input buffer",
            "ok": PTE_SOURCE.exists() and PTE_ADDR + pte_size <= INPUT_ADDR,
        },
        {
            "label": "image input fits in model reserved-memory range",
            "ok": INPUT_ADDR + INPUT_SIZE <= PTE_ADDR + MODEL_REGION_SIZE,
        },
    ]

    return {
        "ok": all(item["ok"] for item in checks),
        "checks": checks,
        "cmdline": cmdline,
        "iomem": iomem,
    }


def ensure_debugfs() -> None:
    if TRACE.exists():
        return
    subprocess.run(
        ["mount", "-t", "debugfs", "none", "/sys/kernel/debug"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def install_firmware() -> None:
    shutil.copyfile(FIRMWARE_SOURCE, FIRMWARE_DEST)


def stage_pte() -> int:
    return write_devmem(PTE_ADDR, PTE_SOURCE.read_bytes())


def stage_input(data: bytes) -> int:
    if len(data) != INPUT_SIZE:
        raise ValueError(f"input tensor must be {INPUT_SIZE} bytes, got {len(data)}")
    return write_devmem(INPUT_ADDR, data)


def write_devmem(addr: int, data: bytes) -> int:
    base = addr - (addr % PAGE_SIZE)
    offset = addr - base
    with open("/dev/mem", "r+b", buffering=0) as devmem:
        mapped = mmap.mmap(
            devmem.fileno(),
            offset + len(data),
            mmap.MAP_SHARED,
            mmap.PROT_WRITE,
            offset=base,
        )
        try:
            mapped.seek(offset)
            mapped.write(data)
        finally:
            mapped.close()
    return len(data)


def read_devmem(addr: int, size: int) -> bytes:
    base = addr - (addr % PAGE_SIZE)
    offset = addr - base
    with open("/dev/mem", "rb", buffering=0) as devmem:
        mapped = mmap.mmap(
            devmem.fileno(),
            offset + size,
            mmap.MAP_SHARED,
            mmap.PROT_READ,
            offset=base,
        )
        try:
            mapped.seek(offset)
            return mapped.read(size)
        finally:
            mapped.close()


def remoteproc_state() -> str:
    return read_text(RPROC / "state").strip() or "unknown"


def start_runner(input_data: bytes | None = None) -> dict:
    prereq = check_prerequisites()
    if not prereq["ok"]:
        return analyze_trace(
            f"remoteproc_state={remoteproc_state()}\n",
            ["Board prerequisite check failed"],
            prereq,
        )

    ensure_debugfs()
    install_firmware()
    pte_size = stage_pte()
    pte_magic_after_pte = read_devmem(PTE_ADDR + 4, 4)
    input_size = stage_input(input_data) if input_data is not None else 0
    pte_magic_after_input = read_devmem(PTE_ADDR + 4, 4)

    errors = []
    try:
        write_text(RPROC / "state", "stop")
    except OSError as exc:
        errors.append(f"stop ignored: {exc}")

    write_text(RPROC / "firmware", FIRMWARE_NAME)
    write_text(RPROC / "state", "start")

    deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
    trace = ""
    while time.monotonic() < deadline:
        trace = read_text(TRACE)
        if "Program complete, exiting" in trace:
            break
        time.sleep(0.5)

    state = remoteproc_state()
    combined = (
        f"remoteproc_state={state}\n"
        f"staged_pte_bytes={pte_size}\n"
        f"staged_pte_addr=0x{PTE_ADDR:x}\n"
        f"pte_magic_after_pte={pte_magic_after_pte!r}\n"
        f"pte_magic_after_input={pte_magic_after_input!r}\n"
        f"staged_input_bytes={input_size}\n"
        f"staged_input_addr=0x{INPUT_ADDR:x}\n"
        f"{trace}"
    )
    return analyze_trace(combined, errors, prereq)


def labels() -> list[str]:
    try:
        return [line.strip() for line in LABELS_SOURCE.read_text().splitlines()]
    except FileNotFoundError:
        return []


def raw_float(raw: int) -> float:
    return struct.unpack("<f", struct.pack("<I", raw & 0xFFFFFFFF))[0]


def classification_from_trace(trace: str) -> dict | None:
    match = re.search(r"CM33: top1 index=(\d+) score_raw=(-?\d+)", trace)
    if not match:
        return None
    index = int(match.group(1))
    raw = int(match.group(2))
    names = labels()
    label = names[index] if 0 <= index < len(names) else f"class {index}"
    result = {
        "index": index,
        "label": label,
        "score": raw_float(raw),
    }

    top5 = re.search(
        r"CM33: top5 index=([0-9,]+) score_raw=([-0-9,]+)",
        trace,
    )
    if top5:
        top_indices = [int(item) for item in top5.group(1).split(",")]
        top_raw = [int(item) for item in top5.group(2).split(",")]
        result["top5"] = [
            {
                "index": idx,
                "label": names[idx] if 0 <= idx < len(names) else f"class {idx}",
                "score": raw_float(raw_value),
            }
            for idx, raw_value in zip(top_indices, top_raw)
        ]
    return result


def analyze_trace(
    trace: str,
    errors: list[str] | None = None,
    prereq: dict | None = None,
) -> dict:
    checks = [
        {"label": label, "needle": needle, "ok": needle in trace}
        for label, needle in CHECKS
    ]
    interesting_lines = []
    prefixes = (
        "remoteproc_state=",
        "staged_pte_",
        "staged_input_",
        "I: Test Case",
        "I [arm_executor_runner.cpp:",
        "CM33:",
        "  Output[",
        "    [",
    )
    for line in trace.splitlines():
        if line.startswith(prefixes):
            interesting_lines.append(line)

    prereq = prereq or check_prerequisites()
    ok = prereq["ok"] and all(item["ok"] for item in checks)
    return {
        "ok": ok,
        "prerequisites": prereq,
        "checks": checks,
        "summary": "\n".join(interesting_lines),
        "trace": trace,
        "errors": errors or [],
        "classification": classification_from_trace(trace),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.post("/api/run")
def run_inference():
    try:
        return jsonify(start_runner())
    except Exception as exc:
        trace = read_text(TRACE)
        return jsonify(
            analyze_trace(
                f"remoteproc_state={remoteproc_state()}\n{trace}",
                [f"{type(exc).__name__}: {exc}"],
            )
        ), 500


@app.post("/api/run-image")
def run_image_inference():
    try:
        return jsonify(start_runner(request.get_data()))
    except Exception as exc:
        trace = read_text(TRACE)
        return jsonify(
            analyze_trace(
                f"remoteproc_state={remoteproc_state()}\n{trace}",
                [f"{type(exc).__name__}: {exc}"],
            )
        ), 500


@app.get("/api/trace")
def get_trace():
    trace = f"remoteproc_state={remoteproc_state()}\n{read_text(TRACE)}"
    return jsonify(analyze_trace(trace))


@app.get("/api/prerequisites")
def get_prerequisites():
    return jsonify(check_prerequisites())


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=3000)
