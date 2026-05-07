## Development

Use Docker Compose for local build checks. Use `topo deploy` from the repository
root to rebuild the deployable images and restart the target.

The two common loops are:

* Change the ExecuTorch `.pte` exporter.
* Change the CM33 runner build script or runner patches.

Both Compose files import GHCR cache layers by default, but still build from the
local Dockerfiles and local source files.

### Rebuild the `.pte` model

The ExecuTorch container is defined in `containers/executorch`.

For an interactive shell:

```bash
cd containers/executorch
docker compose up -d --build executorch
docker compose exec executorch bash
```

Inside the container, rebuild the current MobileNetV2 program:

```bash
source /workspace/executorch/examples/arm/arm-scratch/setup_path.sh
python /usr/local/bin/export_mv2_imx93.py
```

For a one-shot host command:

```bash
cd containers/executorch
docker compose run --rm --build mv2-build
```

The exporter writes:

```text
/workspace/build/mv2-imx93/mv2_ethosu65_256.pte
```

Edit `containers/executorch/export_mv2_imx93.py` to change the model. It
currently exports MobileNetV2, quantizes for `ethos-u65-256`, lowers with the
Arm partitioner, and writes `mv2_ethosu65_256.pte`.

Keep that filename unless you need to change it. If you rename it, update:

* `app/Dockerfile`, which copies the artifact into the web app image.
* `PTE_SOURCE` in `app/src/app.py`, which stages the `.pte` into reserved
  memory at runtime.

Keep the model contract aligned across the stack:

* The web UI sends a `224x224` float32 NCHW ImageNet tensor.
* `app/src/app.py` expects `602112` input bytes.
* The runner patch reads the input at `ET_INPUT_ADDR=0xC036D000`.
* `app/src/data/imagenet_classes.txt` supplies the result labels.

If the model input, output, labels, or memory layout changes, update the web app
and runner patch in the same change.

Deploy from the repository root:

```bash
cd ../..
topo deploy --target <user@hostname>
```

`topo deploy` rebuilds the `pte-artifacts` stage, rebuilds the web app image
with the `.pte`, and restarts the target services.

### Rebuild the CM33 runner

The runner build uses the `runner-base` stage in
`containers/executorch/Dockerfile`.

For a shell in the runner build environment:

```bash
cd containers/executorch
docker compose run --rm --build --entrypoint bash runner-build -l
```

To rebuild the firmware from the host:

```bash
cd containers/executorch
docker compose run --rm --build runner-build
```

The output is copied to:

```text
artifacts/runner/executorch_runner_cm33.elf
```

Each runner build starts from `/opt/Executorch_runner_cm33`, copies it to
`/workspace/runner`, applies the upstream patches, applies
`containers/executorch/patches/runner`, applies the scripted i.MX 93 remoteproc
and RPMsg fixes in `containers/executorch/build-runner.sh`, then runs the CMake
release build.

Do not keep source edits only in `/workspace/runner`; that directory is
regenerated on every build. Put durable changes in either:

* `containers/executorch/patches/runner`
* `containers/executorch/build-runner.sh`

Then rebuild from a clean run.

Deploy from the repository root:

```bash
cd ../..
topo deploy --target <user@hostname>
```

`topo deploy` rebuilds the `runner-runtime` image, packages
`executorch_runner_cm33.elf` as the remoteproc entrypoint, and restarts the CM33
service. The web app Analysis panel shows the `CM33:` RPMsg lines used for
completion and top-k output.
