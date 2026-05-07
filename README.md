# MobileNetV2 Classifier on FRDM i.MX 93 Development Board NPU

> This project is a [Topo](https://github.com/arm/topo) template and follows the
> [Topo Template Format Specification](https://github.com/arm/Topo-Template-Format).
> It runs an ExecuTorch MobileNetV2 image classifier on an FRDM i.MX 93 board
> with Arm Ethos-U acceleration.


This project deploys a web application to the Cortex-A. The web app accepts an
image, prepares it as a MobileNetV2 input tensor, writes the tensor and
ExecuTorch program into reserved physical memory, sends a `RUN` command to a
resident Cortex-M33 firmware runner over `RPMsg`, and displays the
classification results returned by the Cortex-M33 service.

It demonstrates:

* Building an ExecuTorch `.pte` program for MobileNetV2 and Ethos-U65.
* Building a Cortex-M33 ExecuTorch runner firmware image.
* Packaging the CM33 runner as a `remoteproc-runtime` container image.
* Sharing model and input buffers between Linux and the Cortex-M core through
  reserved memory.
* Starting the Cortex-M firmware through `remoteproc-runtime`.
* Sending inference commands and receiving classification results over `RPMsg`.
* Displaying top-1 and top-5 ImageNet classifications in a browser.

## Requirements

* A FRDM i.MX 93 board running Linux, with SSH root access and Docker installed.
* Host tools for the device-tree setup helper: `ssh`, `scp`, `dtc`, and
  `python3`.
* A one-time device-tree update that reserves the Ethos-U and model memory
  ranges. This repository includes `patch_device_tree.py` to apply it.
* ~25GB free disk space and network access for the first build. The
  build downloads ExecuTorch, the Arm GNU toolchain, MCUX SDK components,
  RPMsg-Lite, and runner sources.

## FRDM i.MX 93 setup

Before deploying, update the board device tree so Linux reserves the memory used
by Ethos-U65 and by the ExecuTorch model/input buffers. Run the Python helper
from this repository on your host machine:

```bash
python3 patch_device_tree.py root@<target>
```

The helper fetches the live device tree over SSH, applies the required changes,
builds a patched DTB, and then asks for confirmation before:

* changing the board's boot DTB
* running `sync` on the board
* rebooting the board

By default it installs to:

```text
/run/media/boot-mmcblk1p1/imx93-11x11-frdm.dtb
```

If your image uses a different boot partition path, pass it explicitly:

```bash
python3 patch_device_tree.py root@<target> --boot-dtb /path/to/imx93-11x11-frdm.dtb
```

## Usage

The easiest way to deploy is with `topo`. Install it by following the
instructions at [github.com/arm/topo](https://github.com/arm/topo).

In the commands below, `<user@hostname>` is the SSH address of the FRDM i.MX 93
board.

### Check the target's health using `topo`

Check the target's health using `topo`'s health and fix any issues if necessary:

```bash
topo health --target <user@hostname>
```

### Install remoteproc-runtime on the target using `topo`

Topo uses [remoteproc-runtime](https://github.com/arm/remoteproc-runtime) to
deploy containers to remote processors. If it is not already installed, install
it with:

```bash
topo install remoteproc-runtime --target <user@hostname>
```

### Clone the project using `topo`

The clone step will ask you for build arguments:

```bash
topo clone git@github.com:Arm-Examples/topo-imx93-npu-deployment.git
```

### Build and deploy the project

The deploy build imports builder cache layers from GHCR by default when
permissions are set up:

```bash
cd topo-imx93-npu-deployment
topo deploy --target <user@hostname>
```

## What You Will See

After deployment completes, open:

```text
http://<target-ip>:3001
```

Select an image from the [ImageNet](https://en.wikipedia.org/wiki/ImageNet)-supported classes and click `Classify`.

The web app publishes the target port `3001` by default. You can override the host port with:

```bash
WEBAPP_PORT=3002 topo deploy --target root@<target>
```

# How to develop

Development instructions are in [DEVELOPMENT.md](DEVELOPMENT.md).
