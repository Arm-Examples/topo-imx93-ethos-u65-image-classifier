import mmap
import re
import select
import struct
import termios
import time
from pathlib import Path

from flask import Flask, jsonify, render_template, request


app = Flask(__name__)

RPROC_NAME = "imx-rproc"
RPMSG_DEVICE = Path("/dev/ttyRPMSG0")
PTE_SOURCE = Path("/opt/mv2-imx93/mv2_ethosu65_256.pte")
PTE_ADDR = 0xC0000000
INPUT_ADDR = 0xC036D000
INPUT_SIZE = 602112
MODEL_REGION_SIZE = 0x400000
LABELS_SOURCE = Path("/opt/mv2-imx93/imagenet_classes.txt")
RUN_TIMEOUT_SECONDS = 25
RPROC_TIMEOUT_SECONDS = 20
EXPECTED_MODEL_REG = bytes.fromhex("00000000c00000000000000000400000")
EXPECTED_ETHOSU_REG = bytes.fromhex("00000000a80000000000000008000000")
PAGE_SIZE = mmap.PAGESIZE
RPMSGTTY_ACTIVATED = False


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


def remoteproc_path() -> Path:
    for candidate in sorted(Path("/sys/class/remoteproc").glob("remoteproc*")):
        name = read_text(candidate / "name").strip()
        if name == RPROC_NAME:
            return candidate

    return Path("/sys/class/remoteproc/remoteproc0")


def remoteproc_state() -> str:
    return read_text(remoteproc_path() / "state").strip() or "unknown"


def remoteproc_active() -> bool:
    return remoteproc_state() in {"running", "attached"}


def wait_for_remoteproc_active() -> None:
    deadline = time.monotonic() + RPROC_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if remoteproc_active():
            return
        time.sleep(0.25)


# maybe too much but thoughts on replacing untyped dicts with dataclasses for better structure?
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
            "label": f"remoteproc {RPROC_NAME} present",
            "ok": read_text(remoteproc_path() / "name").strip() == RPROC_NAME,
        },
        {
            "label": "remoteproc active",
            "ok": remoteproc_active(),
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
        # cmdline and iomem seem completely unused
        "ok": all(item["ok"] for item in checks),
        "checks": checks,
        "cmdline": cmdline,
        "iomem": iomem,
    }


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


def activate_rpmsgtty() -> None:
    """Best-effort activation by writing a char to the ttyRPMSG device."""
    global RPMSGTTY_ACTIVATED

    if RPMSGTTY_ACTIVATED:
        return

    for _ in range(30):
        candidates = [item for item in rpmsg_candidates() if item.exists()]
        if not candidates:
            break
        print("RPMsg TTY not present yet; waiting...")
        time.sleep(1)

    try:
        candidates = [item for item in rpmsg_candidates() if item.exists()]
        if not candidates:
            print("RPMsg TTY not present after 30s; skipping activation")
            return

        with open(candidates[0], "w", buffering=1) as device:
            termios.tcflush(device.fileno(), termios.TCIOFLUSH)
            device.write("PING\n")
            device.flush()

        RPMSGTTY_ACTIVATED = True
        print(f"Activated RPMsg TTY {candidates[0]}")
    except Exception as err:
        print(f"Failed to activate RPMsg TTY: {err}")


def rpmsg_candidates() -> list[Path]:
    configured = [RPMSG_DEVICE]
    # do we want to be doing discovery if we've already configured a device? seems like no since we track RPMSGTTY_ACTIVATED globally
    discovered = sorted(Path("/dev").glob("ttyRPMSG*"))
    # should add item.exists() here since it's asserted in all call sites
    return configured + [item for item in discovered if item not in configured]


def rpmsg_tty_diagnostics() -> str:
    devices = ", ".join(str(item) for item in sorted(Path("/dev").glob("ttyRPMSG*")))
    rpmsg_devices = ", ".join(item.name for item in sorted(Path("/sys/bus/rpmsg/devices").glob("*")))
    rpmsg_drivers = ", ".join(item.name for item in sorted(Path("/sys/bus/rpmsg/drivers").glob("*")))

    return (
        f"configured_device={RPMSG_DEVICE}; "
        f"remoteproc={remoteproc_path()}; "
        f"remoteproc_state={remoteproc_state()}; "
        f"tty_devices={devices or 'none'}; "
        f"rpmsg_devices={rpmsg_devices or 'none'}; "
        f"rpmsg_drivers={rpmsg_drivers or 'none'}"
    )


def run_rpmsg_command(command: str) -> str:
    last_error = None
    activate_rpmsgtty()
    deadline = time.monotonic() + RUN_TIMEOUT_SECONDS

    while time.monotonic() < deadline:
        for device in rpmsg_candidates():
            if not device.exists():
                continue
            try:
                with open(device, "r+b", buffering=0) as rpmsg:
                    termios.tcflush(rpmsg.fileno(), termios.TCIOFLUSH)
                    rpmsg.write(command.encode("ascii"))
                    output = bytearray()
                    while time.monotonic() < deadline:
                        timeout = max(0, min(0.5, deadline - time.monotonic()))
                        readable, _, _ = select.select([rpmsg], [], [], timeout)
                        if not readable:
                            continue
                        chunk = rpmsg.read(512)
                        if not chunk:
                            continue
                        output.extend(chunk)
                        text = output.decode("utf-8", errors="replace")
                        if "CM33: done status=" in text:
                            return text
            except OSError as exc:
                last_error = f"{device}: {exc}"
        time.sleep(0.25)

    if last_error is not None:
        raise TimeoutError(f"RPMsg command timed out; last error: {last_error}")
    raise TimeoutError(
        "RPMsg command timed out; no ttyRPMSG device responded. "
        f"{rpmsg_tty_diagnostics()}"
    )


def start_runner(input_data: bytes) -> dict:
    wait_for_remoteproc_active()
    prereq = check_prerequisites()
    if not prereq["ok"]:
        return analyze_output(
            f"remoteproc_state={remoteproc_state()}\n"
            f"remoteproc_active={str(remoteproc_active()).lower()}\n",
            ["Board prerequisite check failed"],
            prereq,
        )

    pte_size = write_devmem(PTE_ADDR, PTE_SOURCE.read_bytes())
    pte_magic_after_pte = read_devmem(PTE_ADDR + 4, 4)
    input_size = stage_input(input_data)
    pte_magic_after_input = read_devmem(PTE_ADDR + 4, 4)
    rpmsg_output = run_rpmsg_command("RUN\n")

    state = remoteproc_state()
    combined = (
        f"remoteproc_state={state}\n"
        f"remoteproc_active={str(remoteproc_active()).lower()}\n"
        f"staged_pte_bytes={pte_size}\n"
        f"staged_pte_addr=0x{PTE_ADDR:x}\n"
        f"pte_magic_after_pte={pte_magic_after_pte!r}\n"
        f"pte_magic_after_input={pte_magic_after_input!r}\n"
        f"staged_input_bytes={input_size}\n"
        f"staged_input_addr=0x{INPUT_ADDR:x}\n"
        f"{rpmsg_output}"
    )
    return analyze_output(combined, [], prereq)


def raw_float(raw: int) -> float:
    return struct.unpack("<f", struct.pack("<I", raw & 0xFFFFFFFF))[0]


def classification_from_output(output: str) -> dict | None:
    match = re.search(r"CM33: top1 index=(\d+) score_raw=(-?\d+)", output)
    if not match:
        return None
    index = int(match.group(1))
    raw = int(match.group(2))
    # might be neater to cache this up front rather than reading and parsing the labels file on every inference - wdyt?
    names = [line.strip() for line in LABELS_SOURCE.read_text().splitlines()]
    label = names[index] if 0 <= index < len(names) else f"class {index}"
    result = {
        "index": index,
        "label": label,
        "score": raw_float(raw),
    }

    top5 = re.search(
        r"CM33: top5 index=([0-9,]+) score_raw=([-0-9,]+)",
        output,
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


# better name might be create_output? 
# also we always pass in remoteproc_active() and remoteproc_state() as part of the output string
# but 1. we also have that info in the prereq dict 2. we stringify it into output and then re-parse it
def analyze_output(
    output: str,
    errors: list[str] | None = None,
    prereq: dict | None = None,
) -> dict:
    # similar to the checks performed in check_prerequisites - substring parsing + an 'ok' rollup - could we unify these?
    # also preferred check_prerequisites' explicit inline checks over checks = [...] \n checks = [...] here
    checks = [
        ("remoteproc active", "remoteproc_active=true"),
        ("RPMsg completion emitted", "CM33: done status=ok"),
        ("Top-1 classification emitted", "CM33: top1 index="),
        ("Top-5 classification emitted", "CM33: top5 index="),
    ]
    checks = [
        {"label": label, "needle": needle, "ok": needle in output}
        for label, needle in checks
    ]
    interesting_lines = [] # rename to summary_lines?
    prefixes = (
        "remoteproc_state=",
        "remoteproc_active=",
        "staged_pte_",
        "staged_input_",
        "CM33:",
    )
    for line in output.splitlines():
        if line.startswith(prefixes):
            interesting_lines.append(line)

    prereq = prereq or check_prerequisites()
    ok = prereq["ok"] and all(item["ok"] for item in checks)
    return {
        "ok": ok,
        "prerequisites": prereq,
        "checks": checks,
        "summary": "\n".join(interesting_lines),
        "errors": errors or [],
        "classification": classification_from_output(output),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.post("/api/run-image")
def run_image_inference():
    try:
        return jsonify(start_runner(request.get_data()))
    except Exception as exc:
        return jsonify(
            analyze_output(
                f"remoteproc_state={remoteproc_state()}\n"
                f"remoteproc_active={str(remoteproc_active()).lower()}\n",
                [f"{type(exc).__name__}: {exc}"],
            )
        ), 500


@app.get("/api/prerequisites")
def get_prerequisites():
    return jsonify(check_prerequisites())


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=3000)
