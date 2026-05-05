# MobileNetV2 Classifier on i.MX93

> This project is a Topo template for running an ExecuTorch MobileNetV2 image
> classifier on an i.MX93 board with Arm Ethos-U acceleration.

This project deploys a web application to the Cortex-A side of an i.MX93 board.
The web app accepts an image, prepares it as a MobileNetV2 input tensor, writes
the tensor and ExecuTorch program into reserved physical memory, sends a `RUN`
command to a resident CM33 firmware runner over RPMsg, and displays the
classification results returned by the CM33 service.

It demonstrates:

* Building an ExecuTorch `.pte` program for MobileNetV2 and Ethos-U65.
* Building a CM33 ExecuTorch runner firmware image.
* Packaging the CM33 runner as a `remoteproc-runtime` container image.
* Sharing model and input buffers between Linux and the Cortex-M core through
  reserved memory.
* Starting the Cortex-M firmware through `remoteproc-runtime`.
* Sending inference commands and receiving classification results over RPMsg.
* Displaying top-1 and top-5 ImageNet classifications in a browser.

## Requirements

* An i.MX93 board running Linux, with SSH root access and Docker installed.
* A board image with `/dev/ethosu0`, `/dev/mem`, and Linux remoteproc support.
* A one-time device-tree update that reserves the Ethos-U and model memory
  ranges described below.
* [topo](https://github.com/arm/topo) installed on the development machine.
* Enough disk space and network access for the first build. The build downloads
  ExecuTorch, the Arm GNU toolchain, MCUX SDK components, RPMsg-Lite, and
  runner sources.

The CM33 runner is deployed as a remoteproc container. The web app container
runs privileged and mounts `/sys`, `/dev`, and `/dev/mem` from the target so it
can stage buffers in reserved memory, inspect remoteproc state, and open the
RPMsg TTY device exposed by the CM33 firmware.

## Board Setup

Before deploying, update the board device tree so Linux reserves the memory used
by Ethos-U and by the ExecuTorch model/input buffers.

Dump the live device tree from the target:

```bash
mkdir -p devicetree
ssh root@<target> 'cat /sys/firmware/fdt' > devicetree/live.dtb
dtc -I dtb -O dts -o devicetree/live.dts devicetree/live.dtb
```

Edit `devicetree/live.dts`.

Under `reserved-memory`, add the model memory range:

```dts
model@c0000000 {
	reg = <0x00 0xc0000000 0x00 0x400000>;
	no-map;
};
```

Update the Ethos-U reserved-memory node so it is reserved and not reusable:

```dts
ethosu_region@A8000000 {
	compatible = "shared-dma-pool";
	reg = <0x00 0xa8000000 0x00 0x8000000>;
	no-map;
	phandle = <0x60>;
};
```

Add `iomem=relaxed` to `chosen.bootargs`. For example:

```dts
bootargs = "clk-imx93.mcore_booted console=ttyLP0,115200 earlycon root=/dev/mmcblk1p2 rootwait rw iomem=relaxed";
```

Build the patched DTB:

```bash
dtc -I dts -O dtb -o devicetree/patched.dtb devicetree/live.dts
```

Copy it to the board:

```bash
scp devicetree/patched.dtb root@<target>:/tmp/patched.dtb
```

Install it on the board. Adjust the boot partition path if your image uses a
different one:

```bash
ssh root@<target>

cp /run/media/boot-mmcblk1p1/imx93-11x11-frdm.dtb \
   /run/media/boot-mmcblk1p1/imx93-11x11-frdm.dtb.bak

cp /tmp/patched.dtb \
   /run/media/boot-mmcblk1p1/imx93-11x11-frdm.dtb

sync
reboot
```

After reboot, the web app checks the target for the expected memory map:

* Model region: `0xC0000000`, size `0x400000` bytes.
* Image input buffer: `0xC036D000`, size `602112` bytes.
* Ethos-U region: `0xA8000000`, size `0x8000000` bytes.

## Usage

The easiest way to deploy is with `topo`.

Check the target health first:

```bash
topo health --target root@<target>
```

Deploy the project:

```bash
topo deploy --target root@<target>
```

The deploy build imports builder cache layers from GHCR by default:

```text
ghcr.io/arm-examples/topo-imx93-npu-deployment/executorch-base:24.04
ghcr.io/arm-examples/topo-imx93-npu-deployment/imx93-runner-build:24.04
```

For private packages, log in before deploying:

```bash
docker login ghcr.io -u <github-user>
topo deploy --target root@<target>
```

Override the cache image tags when needed:

```bash
EXECUTORCH_BASE_CACHE_IMAGE=ghcr.io/<owner>/topo-imx93-npu-deployment/executorch-base:<tag> \
IMX93_RUNNER_BUILD_CACHE_IMAGE=ghcr.io/<owner>/topo-imx93-npu-deployment/imx93-runner-build:<tag> \
topo deploy --target root@<target>
```

The first build can take a while because it builds both generated artifacts:

* `mv2_ethosu65_256.pte`: the quantized MobileNetV2 ExecuTorch program for
  Ethos-U65.
* `executorch_runner_cm33.elf`: the CM33 firmware runner patched for image input
  and RPMsg result output.

The CM33 runner is packaged as a `remoteproc-runtime` image. The final image is
`FROM scratch`, contains only `/executorch_runner_cm33.elf`, and is annotated
with `remoteproc.name=${REMOTEPROC:-imx-rproc}`.

## What You Will See

After deployment completes, open:

```text
http://<target-ip>:3001
```

Select an image and click `Classify`.

The web app publishes container port `3000` on target port `3001` by default.
If that target port is already in use, stop the old container that owns it or
override the host port:

```bash
WEBAPP_PORT=3002 topo deploy --target root@<target>
```

The page shows:

* The selected image preview.
* Board prerequisite checks.
* Inference checks.
* Top-1 and top-5 ImageNet classification results.
* A compact analysis log.
* The raw CM33 trace output.

## How It Works

The browser preprocesses the selected image into the tensor format expected by
MobileNetV2:

* `224x224`
* RGB
* NCHW layout
* `float32`
* ImageNet normalization

The Flask app receives the tensor at `/api/run-image`, then:

1. Verifies the board prerequisites.
2. Mounts debugfs if needed.
3. Writes the `.pte` file to physical address `0xC0000000`.
4. Writes the input tensor to physical address `0xC036D000`.
5. Sends `RUN` to the CM33 runner over `/dev/ttyRPMSG0` by default. Before the
   first command, the web app uses the same activation hack as the i.MX93
   lightbulb template: it waits for a ttyRPMSG node and writes `PING` to bind
   the peer. Override `RPMSG_DEVICE` if your board exposes the endpoint through
   a different `/dev/ttyRPMSG*` node.
6. Reads `CM33: top1 ...`, `CM33: top5 ...`, and `CM33: done ...` lines from
   RPMsg.
7. Parses the top-1 and top-5 result lines.

The CM33 runner initializes remoteproc resources, creates endpoint address `30`,
announces an NXP-compatible RPMsg TTY endpoint named
`rpmsg-virtual-tty-channel-1`, then stays resident. It loads the PTE on the first
`RUN` command and reuses the loaded ExecuTorch method for subsequent images,
refreshing the input tensor from reserved memory each time.

## Project Structure

```text
.
+-- app/
|   +-- Dockerfile
|   +-- compose.yaml
|   +-- src/
|       +-- app.py
|       +-- static/style.css
|       +-- templates/index.html
+-- containers/executorch/
|   +-- Dockerfile
|   +-- build-runner.sh
|   +-- docker-entrypoint.sh
|   +-- export_mv2_imx93.py
|   +-- patches/
+-- compose.yaml
+-- README.md
```

## Useful Commands

Build only the ExecuTorch PTE artifact:

```bash
docker compose build pte-artifacts
```

Build only the CM33 runner artifact:

```bash
docker compose build runner-artifacts
```

Build the CM33 runner remoteproc-runtime image:

```bash
docker compose build cm33-runner
```

Build the web app image:

```bash
docker compose build webapp
```

Inspect the remoteproc state on the target:

```bash
ssh root@<target> 'cat /sys/class/remoteproc/remoteproc0/state'
```

Inspect the CM33 trace on the target:

```bash
ssh root@<target> 'cat /sys/kernel/debug/remoteproc/remoteproc0/trace0'
```

## Troubleshooting

If the web page reports failed board checks, verify the patched DTB is active
and that the target exposes `/dev/ethosu0`, `/dev/mem`, and
`/sys/class/remoteproc/remoteproc0`.

If the model or input checks fail, confirm the reserved-memory addresses match
the values in this README. The PTE is staged at `0xC0000000`, and the image input
is staged at `0xC036D000`.

If remoteproc does not start the firmware, check the remoteproc state and trace
from the target shell. Also confirm the board has been prepared for Cortex-M
remoteproc boot according to the board image documentation.

If the web app times out waiting for RPMsg, check that the CM33 runner announced
its `rpmsg-virtual-tty-channel-1` endpoint and that Linux created a
`/dev/ttyRPMSG*` device. The web app defaults to `/dev/ttyRPMSG0`, waits up to
30 seconds for any ttyRPMSG node, writes a `PING` probe, and then
auto-discovers other `/dev/ttyRPMSG*` nodes. The CM33 firmware uses RPMsg
endpoint address `30`, but that address is not the same thing as the Linux
`/dev/ttyRPMSG*` device number. Override `RPMSG_DEVICE` if your board exposes a
different node.

If the CM33 trace says `RPMsg endpoint 'rpmsg-virtual-tty-channel-1' ready` but no
`/dev/ttyRPMSG*` node appears, the target kernel has not bound an RPMsg TTY
driver to the announced endpoint. On the target, check:

```bash
ls -l /dev/ttyRPMSG* /dev/rpmsg* 2>/dev/null || true
find /sys/bus/rpmsg/drivers -maxdepth 1 -type l -o -type d | sort
modprobe rpmsg_tty || modprobe imx_rpmsg_tty || true
```

If the browser shows no classification, open the `Trace` panel. The web app
expects the CM33 runner to emit `CM33: top1 index=...` and
`CM33: top5 index=...` lines over RPMsg.
