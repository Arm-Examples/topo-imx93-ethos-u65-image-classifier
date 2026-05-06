# Common build toolbox used by both artifact pipelines.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS build-base

ENV DEBIAN_FRONTEND=noninteractive

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

WORKDIR /opt

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        ccache \
        cmake \
        curl \
        git \
        libboost-all-dev \
        ninja-build \
        patch \
        python-is-python3 \
        python3-dev \
        python3-pip \
        python3-venv \
        rsync \
        vim \
        xz-utils && \
    rm -rf /var/lib/apt/lists/*


# ExecuTorch environment and PTE artifact pipeline.
FROM build-base AS executorch-base

RUN python3 -m venv /opt/venv

ENV VIRTUAL_ENV=/opt/venv
ENV PATH="/usr/lib/ccache:${VIRTUAL_ENV}/bin:${PATH}"
ENV CCACHE_DIR=/ccache

RUN python -m pip install --no-cache-dir \
        pip==26.0.1 \
        setuptools==82.0.1 \
        wheel==0.47.0

# ExecuTorch version v1.2.0
RUN git clone https://github.com/pytorch/executorch.git /opt/executorch && \
    cd /opt/executorch && \
    git fetch origin 0b0e2c5cdd67c8b4396a46ea1d1aa72ffb0128d7 && \
    git checkout FETCH_HEAD && \
    git submodule sync && \
    git submodule update --init --recursive

RUN cd /opt/executorch && ./install_executorch.sh

RUN pip list | grep executorch

RUN cd /opt/executorch && \
    ./examples/arm/setup.sh --i-agree-to-the-contained-eula

COPY export_mv2_imx93.py /usr/local/bin/export_mv2_imx93.py
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh /usr/local/bin/export_mv2_imx93.py && \
    mkdir -p /workspace/build /ccache

WORKDIR /workspace/executorch

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["bash"]


FROM executorch-base AS pte-builder

ENTRYPOINT []

RUN mkdir -p /workspace/executorch /workspace/build /ccache && \
    rsync -a --delete /opt/executorch/ /workspace/executorch/

WORKDIR /workspace/executorch

RUN source /workspace/executorch/examples/arm/arm-scratch/setup_path.sh && \
    python /usr/local/bin/export_mv2_imx93.py


FROM busybox:1.36 AS pte-artifacts

COPY --from=pte-builder /workspace/build/mv2-imx93/mv2_ethosu65_256.pte /artifacts/mv2_ethosu65_256.pte


FROM python:3.12-slim AS pte-model-explorer

ARG VISUALIZE_PTE_MODEL=NO
ENV VISUALIZE_PTE_MODEL=${VISUALIZE_PTE_MODEL}
ENV MODEL_DIR=/models/mv2-imx93
ENV MODEL_EXPLORER_HOST=0.0.0.0
ENV MODEL_EXPLORER_PORT=8080

RUN case "${VISUALIZE_PTE_MODEL}" in \
        yes|YES|y|Y|true|TRUE|1|on|ON) \
            pip install --no-cache-dir pte-adapter-model-explorer==0.0.2 ;; \
    esac

COPY --from=pte-builder /workspace/build/mv2-imx93 /models/mv2-imx93
COPY visualize_pte.py /usr/local/bin/visualize_pte.py

EXPOSE 8080

CMD ["python", "/usr/local/bin/visualize_pte.py"]


# CM33 runner environment and firmware artifact pipeline.
FROM build-base AS runner-base

ENTRYPOINT []

ARG BUILDARCH
ARG MCUXSDK_MANIFEST_URL=https://github.com/nxp-mcuxpresso/mcuxsdk-manifests.git
ARG MCUXSDK_MANIFEST_REV=v25.09.00

ENV ARMGCC_DIR=/opt/armgcc
ENV SdkRootDirPath=/opt/mcuxsdk-root
ENV MCUX_VENV_PATH=/opt/mcux-venv/bin
ENV PATH="${MCUX_VENV_PATH}:${ARMGCC_DIR}/bin:${PATH}"

RUN case "${BUILDARCH}" in \
        amd64|x86|x86_64) armgcc_host="x86_64" ;; \
        arm64|aarch64) armgcc_host="aarch64" ;; \
        *) echo "Unsupported build architecture for Arm GNU Toolchain: ${BUILDARCH}" >&2; exit 1 ;; \
    esac && \
    curl -fsSL "https://developer.arm.com/-/media/Files/downloads/gnu/14.2.rel1/binrel/arm-gnu-toolchain-14.2.rel1-${armgcc_host}-arm-none-eabi.tar.xz" -o /tmp/armgcc.tar.xz && \
    mkdir -p /opt/armgcc-extract && \
    tar -xf /tmp/armgcc.tar.xz -C /opt/armgcc-extract --strip-components=1 && \
    ln -s /opt/armgcc-extract "${ARMGCC_DIR}" && \
    rm -f /tmp/armgcc.tar.xz && \
    "${ARMGCC_DIR}/bin/arm-none-eabi-gcc" --version | sed -n '1p'

RUN python3 -m venv /opt/mcux-venv && \
    python -m pip install --upgrade --no-cache-dir \
        pip \
        setuptools \
        wheel \
        west \
        jsonschema \
        pykwalify

RUN west init \
        -m "${MCUXSDK_MANIFEST_URL}" \
        "${SdkRootDirPath}" \
        --mr "${MCUXSDK_MANIFEST_REV}" && \
    cd "${SdkRootDirPath}" && \
    west config commands.allow_extensions true && \
    west update -n -o=--depth=1 \
        core \
        CMSIS \
        mcuxsdk-tool-data \
        mcu-sdk-examples \
        mcu-sdk-components \
        mcux-devices-imx \
        rpmsg-lite \
        mcux-sdk-middleware-eiq \
        mcux-sdk-middleware-tensorflow \
        mcux-sdk-middleware-mpp && \
    if [ -f "${SdkRootDirPath}/mcuxsdk/scripts/requirements.txt" ]; then \
        python -m pip install --no-cache-dir -r "${SdkRootDirPath}/mcuxsdk/scripts/requirements.txt"; \
    fi

RUN git clone https://github.com/fidel-makatia/Executorch_runner_cm33.git /opt/Executorch_runner_cm33 && \
    cd /opt/Executorch_runner_cm33 && \
    git fetch origin ffc85e25a421e07b30e92c30c69b9cdccfdd6b92 && \
    git checkout ffc85e25a421e07b30e92c30c69b9cdccfdd6b92

COPY build-runner.sh /usr/local/bin/build-runner.sh
COPY patches /usr/local/share/mv2-imx93-patches
RUN chmod +x /usr/local/bin/build-runner.sh

WORKDIR /workspace/runner

CMD ["/usr/local/bin/build-runner.sh"]


FROM runner-base AS runner-builder

ENTRYPOINT []

RUN /usr/local/bin/build-runner.sh /artifacts


FROM busybox:1.36 AS runner-artifacts

COPY --from=runner-builder /artifacts/executorch_runner_cm33.elf /artifacts/executorch_runner_cm33.elf


FROM scratch AS runner-runtime

COPY --from=runner-builder /artifacts/executorch_runner_cm33.elf /executorch_runner_cm33.elf

ENTRYPOINT ["/executorch_runner_cm33.elf"]
