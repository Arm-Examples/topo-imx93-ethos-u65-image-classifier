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
* A one-time device-tree update that reserves the Ethos-U and model memory
  ranges described below.
* ~25GB free disk space and network access for the first build. The
  build downloads ExecuTorch, the Arm GNU toolchain, MCUX SDK components,
  RPMsg-Lite, and runner sources.

## FRDM i.MX 93 setup

Before deploying, update the board device tree so Linux reserves the memory used
by Ethos-U65 and by the ExecuTorch model/input buffers.

Dump the live device tree from the target:

```bash
mkdir -p devicetree
ssh root@<target> 'cat /sys/firmware/fdt' > devicetree/live.dtb
dtc -I dtb -O dts -o devicetree/live.dts devicetree/live.dtb
```

Edit `devicetree/live.dts`.

Under `remoteproc-cm33`, add the CM33 power domain if it is not already
present:

```dts
power-domains = <0x61>;
```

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
