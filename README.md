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

The easiest way to deploy is using `topo`. Install it by following the instructions at [github.com/arm/topo](https://github.com/arm/topo).

In the commands below, `<user@hostname>` refers to the SSH address of your STM32MP257 or i.MX93 board.

### Check the target's health using `topo`

Check the target's health and fix any issues if necessary:
```bash
topo health --target <user@hostname>
```

If remoteproc-runtime is unavailable, you can install it following these [instructions](./README.md#install-remoteproc-runtime-on-the-target-using-topo)

### Install remoteproc-runtime on the target using `topo`

Topo uses [remoteproc-runtime](https://github.com/arm/remoteproc-runtime) to deploy containers to remote processors.
If it is not already installed, you can install it using topo:
```bash
topo install remoteproc-runtime --target <user@hostname>
```

### Clone the project using `topo`

The clone step accepts the following optional argument:

* `VISUALIZE_PTE_MODEL`: set to `yes` to include a Model Explorer web interface
  for the compiled ExecuTorch `.pte` model. The default is `NO`.

```bash
topo clone git@github.com:Arm-Examples/topo-imx93-npu-deployment.git
```

To enable `.pte` visualization while cloning:

```bash
topo clone git@github.com:Arm-Examples/topo-imx93-npu-deployment.git VISUALIZE_PTE_MODEL=yes
```

### Build and deploy the project

The deploy build imports builder cache layers from GHCR by default:

```bash
export EXECUTORCH_BASE_CACHE_IMAGE=ghcr.io/arm-examples/topo-imx93-npu-deployment/executorch-base:<tag>
export IMX93_RUNNER_BUILD_CACHE_IMAGE=ghcr.io/arm-examples/topo-imx93-npu-deployment/imx93-runner-build:<tag> 
cd topo-imx93-npu-deployment
topo deploy --target <user@hostname>
```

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

If `VISUALIZE_PTE_MODEL=yes` was set during `topo clone`, Model Explorer is
also published on the URL below with the compiled `.pte` model preloaded. The
Ethos-U delegate subgraphs are visualized from the exported intermediate TOSA
files generated alongside the `.pte`.

```text
http://<target-ip>:8080
```

## How to develop

This project uses Docker Compose for repeatable local artifact builds and
`topo deploy` for target deployment. The development compose file imports
builder cache layers from GHCR by default, while still building from your local
Dockerfile so local Dockerfile changes are layered on top of the cache. The two
main development loops are:

* Build a replacement ExecuTorch `.pte` program, then redeploy the web app that
  stages that program into reserved memory.
* Build a replacement CM33 runner firmware image, then redeploy the
  `remoteproc-runtime` container that starts it.

### Build a replacement `.pte` model

The ExecuTorch build container is defined in `containers/executorch`. Start it
and enter the prepared ExecuTorch workspace:

```bash
cd containers/executorch
docker compose up -d --build executorch
docker compose exec executorch bash
```

The `--build` flag keeps this as a single path for both cases: Docker reuses
matching local or registry-backed layers when they are valid, and rebuilds only
the invalidated layers when you change `containers/executorch/Dockerfile`.
Inside the container, the entrypoint populates `/workspace/executorch` from the
pinned ExecuTorch checkout in `/opt/executorch` on first use. Build outputs are
kept in the `executorch-build` Docker volume at `/workspace/build`, and compiler
cache data is kept in the `executorch-ccache` volume at `/ccache`.

To rebuild the current MobileNetV2 program from inside the container:

```bash
source /workspace/executorch/examples/arm/arm-scratch/setup_path.sh
python /usr/local/bin/export_mv2_imx93.py
```

The exporter writes:

```text
/workspace/build/mv2-imx93/mv2_ethosu65_256.pte
```

For a new model, edit `containers/executorch/export_mv2_imx93.py`. The current
script selects `model_name="mv2"`, quantizes for `ethos-u65-256`, lowers with
the Arm partitioner, and saves the `.pte` file. Keep the output filename as
`mv2_ethosu65_256.pte` for the smallest change, because `app/Dockerfile` copies
that artifact into the web app image as
`/opt/mv2-imx93/mv2_ethosu65_256.pte`. If you rename it, update both the copy in
`app/Dockerfile` and the `PTE_SOURCE` default in `app/src/app.py`.

For a one-shot rebuild without staying in the shell:

```bash
cd containers/executorch
docker compose run --rm --build mv2-build
```

When iterating, keep the model, web preprocessing, labels, and reserved-memory
layout aligned. The web UI currently prepares a `224x224` float32 NCHW ImageNet
tensor, `app/src/app.py` expects `INPUT_SIZE=602112`, and the runner patch maps
that input at `ET_INPUT_ADDR=0xC036D000`. If the replacement model changes input
shape, tensor type, labels, or output format, update the web app and runner
parsing at the same time.

Deploy the new `.pte` by running the normal deploy from the repository root:

```bash
cd ../..
topo deploy --target <user@hostname>
```

`topo deploy` rebuilds the `pte-artifacts` stage, rebuilds the web app image
that embeds the `.pte`, and restarts the target services. This keeps the
iteration loop small: edit the exporter, rebuild the artifact, deploy, then use
the web page and trace output to validate the result.

### Build a replacement CM33 runner

The runner build uses the `runner-base` stage from
`containers/executorch/Dockerfile`. To get a shell in that environment:

```bash
cd containers/executorch
docker compose run --rm --build --entrypoint bash runner-build -l
```

The runner source is cloned into the image at `/opt/Executorch_runner_cm33`.
During each build, `containers/executorch/build-runner.sh` copies that tree to
`/workspace/runner`, applies the upstream runner patches, applies the local
patch in `containers/executorch/patches/runner`, makes the i.MX93 remoteproc and
RPMsg adjustments, and then runs the CMake release build.

To rebuild the firmware from the host:

```bash
cd containers/executorch
docker compose run --rm --build runner-build
```

The local development compose file mounts `build-runner.sh` and `patches/` into
the container, so edits to those files are picked up on the next
`docker compose run --rm --build runner-build`. The output ELF is copied under
the repository root to:

```text
artifacts/runner/executorch_runner_cm33.elf
```

For iterative runner development, prototype carefully: `/workspace/runner` is
regenerated from `/opt/Executorch_runner_cm33` each time the build script runs.
Any source edits made only inside `/workspace/runner` are temporary. Once a
change works, capture it in `containers/executorch/patches/runner` or in
`containers/executorch/build-runner.sh`, then rebuild from a clean run to prove
the change is reproducible.

Deploy the new runner through the normal Topo flow:

```bash
cd ../..
topo deploy --target <user@hostname>
```

The deploy rebuilds the `runner-runtime` image, packages
`executorch_runner_cm33.elf` as the remoteproc container entrypoint, and restarts
the CM33 service on the target. During runner iterations, watch the web app
`Trace` panel and the `CM33:` RPMsg lines; they are the fastest feedback for
startup, RPMsg, model loading, inference completion, and top-k formatting.
