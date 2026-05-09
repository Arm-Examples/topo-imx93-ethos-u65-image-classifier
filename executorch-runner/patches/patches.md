# MCUXSDK patches

## `0001-remoteproc-load-ram-sections-in-place.patch`

This patch is required because this firmware is not booted by a conventional
MCU flash boot flow. It is packaged as the entrypoint of the
`cm33-runner` container and started by `remoteproc-runtime` through the Linux
remoteproc framework:

1. `topo deploy` builds the `runner-runtime` image.
2. The image contains `executorch_runner_cm33.elf` as its entrypoint.
3. On the target, Docker/containerd starts the image with the `io.containerd.remoteproc.v1` runtime.
4. `remoteproc-runtime` gives the ELF to the kernel remoteproc driver for `imx-rproc`.
5. The kernel remoteproc loader copies the ELF loadable segments into the device-memory addresses described by the ELF program headers, sets up the resource table, and releases the Cortex-M33.

In this flow, remoteproc is the loader. It is not programming a persistent MCU flash image and it is not running the same boot path that the default MCUXSDK RAM linker/startup files assume.

The upstream MCUXSDK `MIMX9352xxxxM_ram.ld` script gives `.data` a RAM virtual address but a separate load address in the text/flash region:

```ld
.data : AT(__DATA_ROM)
```

The upstream startup code then initializes `.data` by copying from `__etext`
to `__data_start__`.

That is correct for many bare-metal images where initialized data is stored
after `.text` in a ROM-like load region and the reset handler copies it into
RAM. It is not correct for this remoteproc container flow. The Linux remoteproc
loader has already loaded the ELF segments directly into the target RAM
addresses. There is no separate flash/ROM copy of `.data` for the firmware to
copy from at reset.

The patch makes the ELF match the remoteproc load model:

```diff
-.data : AT(__DATA_ROM)
+.data :
 {
   __DATA_RAM = .;
+  __DATA_ROM = __DATA_RAM;
```

and changes startup to copy `.data` from its in-place RAM address:

```diff
-ldr    r1, =__etext
+ldr    r1, =__data_start__
 ldr    r2, =__data_start__
 ldr    r3, =__data_end__
```

With those changes, the reset handler no longer expects initialized data to
exist in a separate ROM/text load area. The `.data` contents that remoteproc
loaded into RAM are preserved, and the firmware can reach the resource table,
trace buffer, RPMsg setup, and ExecuTorch runner initialization.
