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
`app/Dockerfile` and the `PTE_SOURCE` path in `app/src/app.py`.

For a one-shot rebuild without staying in the shell:

```bash
cd containers/executorch
docker compose run --rm --build mv2-build
```

When iterating, keep the model, web preprocessing, labels, and reserved-memory
layout aligned. The web UI currently prepares a `224x224` float32 NCHW ImageNet
tensor, `app/src/app.py` expects a 602112-byte input, and the runner patch maps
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
the web page to validate the result.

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
patch in `containers/executorch/patches/runner`, makes the i.MX 93 remoteproc and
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
Analysis panel; it surfaces the `CM33:` RPMsg lines used for completion and
top-k formatting.
