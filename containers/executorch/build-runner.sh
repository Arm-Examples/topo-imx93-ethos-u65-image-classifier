#!/usr/bin/env bash
set -euo pipefail

runner_output_dir="${1:-/workspace/runner-output}"

mkdir -p /workspace/runner "${runner_output_dir}"
rsync -a --delete /opt/Executorch_runner_cm33/ /workspace/runner/

cd /workspace/runner

bash /workspace/runner/patches/apply_patches.sh

ld_script="/opt/mcuxsdk-root/mcuxsdk/devices/i.MX/i.MX93/MIMX9352/gcc/MIMX9352xxxxM_ram.ld"
python - "${ld_script}" <<'PYLD'
from pathlib import Path
import sys

p = Path(sys.argv[1])
s = p.read_text()

# Linux remoteproc loads ELF PT_LOAD segments by physical address. The SDK RAM
# linker script gives .data/input/.bss RAM VMAs but flash LMAs via AT(__DATA_ROM),
# which produces unmappable phdrs like 0x0fff3860. For remoteproc, load RAM
# sections directly at their RAM addresses and keep startup's data copy source
# equal to the RAM destination.
if "  .data : AT(__DATA_ROM)" in s:
    s = s.replace("  .data : AT(__DATA_ROM)", "  .data :")
if "__DATA_ROM = __DATA_RAM;" not in s:
    s = s.replace("    __DATA_RAM = .;", "    __DATA_RAM = .;\n    __DATA_ROM = __DATA_RAM;")
s = s.replace(
    '  ASSERT(__DATA_END <= text_end, "region m_text overflowed with text and data")',
    '  /* Remoteproc loads .data directly into RAM; no flash LMA space is used. */',
)
p.write_text(s)
PYLD

startup="/opt/mcuxsdk-root/mcuxsdk/devices/i.MX/i.MX93/MIMX9352/gcc/startup_MIMX9352_cm33.S"
python - "${startup}" <<'PYSTARTUP'
from pathlib import Path
import sys

p = Path(sys.argv[1])
s = p.read_text()

# Remoteproc already loads the ELF .data PT_LOAD segment into RAM. The SDK
# startup assumes a flash image and copies .data from __etext, which clobbers
# remoteproc-loaded function pointers with whatever follows .text in RAM. Copy
# from the RAM destination instead, making startup's data copy a no-op while
# preserving the normal zero-BSS path.
s = s.replace("    ldr    r1, =__etext\n", "    ldr    r1, =__data_start__\n")

p.write_text(s)
PYSTARTUP

rpmsg_platform="/opt/mcuxsdk-root/mcuxsdk/middleware/multicore/rpmsg-lite/lib/rpmsg_lite/porting/platform/imx93_m33/rpmsg_platform.c"
python - "${rpmsg_platform}" <<'PYRPMSG'
from pathlib import Path
import sys

p = Path(sys.argv[1])
s = p.read_text()

# The i.MX93 bare-metal RPMsg-Lite port enables the MU NVIC line in
# platform_init(), before rpmsg_lite_remote_init() has registered virtqueue ISR
# data. With Linux remoteproc, a pending vdev kick can arrive immediately and
# dispatch through an empty ISR table. Keep the IRQ disabled until RPMsg-Lite
# calls platform_interrupt_enable() for a registered virtqueue.
s = s.replace(
    "    NVIC_SetPriority(RPMSG_LITE_M33_A55_MU_IRQn, RPMSG_LITE_MU_IRQ_PRIORITY);\n"
    "    NVIC_EnableIRQ(RPMSG_LITE_M33_A55_MU_IRQn);",
    "    NVIC_SetPriority(RPMSG_LITE_M33_A55_MU_IRQn, RPMSG_LITE_MU_IRQ_PRIORITY);\n"
    "    NVIC_ClearPendingIRQ(RPMSG_LITE_M33_A55_MU_IRQn);\n"
    "    NVIC_DisableIRQ(RPMSG_LITE_M33_A55_MU_IRQn);",
)
s = s.replace(
    '#include "fsl_mu.h"\n',
    '#include "fsl_mu.h"\n\n'
    '#define RSC_TRACE_BUF_SIZE 0xC00U\n'
    'extern char *rsc_trace_buf;\n'
    'extern volatile uint32_t trace_idx;\n\n'
    'static void rpmsg_platform_trace(const char *msg)\n'
    '{\n'
    '    uint32_t idx = trace_idx;\n'
    '    while ((*msg != \'\\0\') && (idx < (RSC_TRACE_BUF_SIZE - 1U)))\n'
    '    {\n'
    '        rsc_trace_buf[idx++] = *msg++;\n'
    '    }\n'
    '    rsc_trace_buf[idx] = \'\\0\';\n'
    '    trace_idx = idx;\n'
    '}\n',
)
s = s.replace(
    "int32_t platform_init(void)\n{\n",
    "int32_t platform_init(void)\n{\n    rpmsg_platform_trace(\"CM33: platform init enter\\n\");\n",
)
s = s.replace(
    "    MU_Init(RPMSG_LITE_M33_A55_MU);\n",
    "    MU_Init(RPMSG_LITE_M33_A55_MU);\n    rpmsg_platform_trace(\"CM33: platform after mu\\n\");\n",
)
s = s.replace(
    "    NVIC_DisableIRQ(RPMSG_LITE_M33_A55_MU_IRQn);\n\n    /* Create lock used in multi-instanced RPMsg */",
    "    NVIC_DisableIRQ(RPMSG_LITE_M33_A55_MU_IRQn);\n    rpmsg_platform_trace(\"CM33: platform after nvic\\n\");\n\n    /* Create lock used in multi-instanced RPMsg */",
)
s = s.replace(
    "    return 0;\n}\n\n/**\n * platform_deinit",
    "    rpmsg_platform_trace(\"CM33: platform init done\\n\");\n    return 0;\n}\n\n/**\n * platform_deinit",
)
p.write_text(s)
PYRPMSG

rpmsg_env="/opt/mcuxsdk-root/mcuxsdk/middleware/multicore/rpmsg-lite/lib/rpmsg_lite/porting/environment/rpmsg_env_bm.c"
python - "${rpmsg_env}" <<'PYENV'
from pathlib import Path
import sys

p = Path(sys.argv[1])
s = p.read_text()

s = s.replace(
    '#include <string.h>\n',
    '#include <string.h>\n\n'
    '#define RSC_TRACE_BUF_SIZE 0xC00U\n'
    'extern char *rsc_trace_buf;\n'
    'extern volatile uint32_t trace_idx;\n\n'
    'static void rpmsg_env_trace(const char *msg)\n'
    '{\n'
    '    uint32_t idx = trace_idx;\n'
    '    while ((*msg != \'\\0\') && (idx < (RSC_TRACE_BUF_SIZE - 1U)))\n'
    '    {\n'
    '        rsc_trace_buf[idx++] = *msg++;\n'
    '    }\n'
    '    rsc_trace_buf[idx] = \'\\0\';\n'
    '    trace_idx = idx;\n'
    '}\n',
)
s = s.replace(
    "int32_t env_init(void)\n{\n    // verify 'env_init_counter'\n"
    "    RL_ASSERT(env_init_counter >= 0);\n"
    "    if (env_init_counter < 0)\n"
    "    {\n"
    "        /* coco begin validated: (env_init_counter < 0) condition will never met unless RAM is corrupted */\n"
    "        return -1;\n"
    "        /* coco end */\n"
    "    }\n",
    "int32_t env_init(void)\n{\n"
    "    rpmsg_env_trace(\"CM33: env init enter\\n\");\n"
    "    if (env_init_counter < 0)\n"
    "    {\n"
    "        env_init_counter = 0;\n"
    "        rpmsg_env_trace(\"CM33: env counter reset\\n\");\n"
    "    }\n",
)
s = s.replace(
    "    env_init_counter++;\n",
    "    env_init_counter++;\n    rpmsg_env_trace(\"CM33: env counter inc\\n\");\n",
)
s = s.replace(
    "    if (1 < env_init_counter)\n    {\n        return 0;\n    }\n",
    "    if (1 < env_init_counter)\n    {\n        rpmsg_env_trace(\"CM33: env init reused\\n\");\n        return 0;\n    }\n",
)
s = s.replace(
    "    (void)memset(isr_table, 0, sizeof(isr_table));\n    return platform_init();\n",
    "    rpmsg_env_trace(\"CM33: env memset isr\\n\");\n    (void)memset(isr_table, 0, sizeof(isr_table));\n    rpmsg_env_trace(\"CM33: env platform\\n\");\n    return platform_init();\n",
)

p.write_text(s)
PYENV

patch_file="/usr/local/share/mv2-imx93-patches/runner/0001-mv2-image-input-and-topk-trace.patch"
if ! patch --dry-run --forward -d /workspace/runner -p1 < "${patch_file}" >/dev/null; then
    echo "Runner patch is already applied or cannot be applied cleanly; continuing if already applied." >&2
    grep -q "rpmsg-tty" /workspace/runner/source/arm_executor_runner.cpp
else
    patch --forward -d /workspace/runner -p1 < "${patch_file}"
fi

runner_source="/workspace/runner/source/arm_executor_runner.cpp"
python - "${runner_source}" <<'PYRUNNER'
from pathlib import Path
import sys

p = Path(sys.argv[1])
s = p.read_text()

old_usage_fault = """/* UsageFault handler with diagnostic info */
void UsageFault_Handler(void) {
    volatile uint32_t *sp;
    __asm volatile("mrs %0, msp" : "=r"(sp));
    uint32_t pc = sp[6];
    uint32_t lr = sp[5];
    uint32_t cfsr = *(volatile uint32_t *)0xE000ED28;
    uint16_t ufsr = (uint16_t)(cfsr >> 16);

    extern volatile uint32_t trace_idx;
    uint32_t idx = trace_idx;
    /* Write a hex dump manually - no snprintf to avoid stack issues */
    static const char hex[] = "0123456789abcdef";
    static const char msg1[] = "CM33: USAGE FAULT PC=0x";
    for (unsigned i = 0; i < sizeof(msg1)-1 && idx < RSC_TRACE_BUF_SIZE-1; i++)
        rsc_trace_buf[idx++] = msg1[i];
    for (int i = 28; i >= 0 && idx < RSC_TRACE_BUF_SIZE-1; i -= 4)
        rsc_trace_buf[idx++] = hex[(pc >> i) & 0xf];
    static const char msg2[] = " LR=0x";
    for (unsigned i = 0; i < sizeof(msg2)-1 && idx < RSC_TRACE_BUF_SIZE-1; i++)
        rsc_trace_buf[idx++] = msg2[i];
    for (int i = 28; i >= 0 && idx < RSC_TRACE_BUF_SIZE-1; i -= 4)
        rsc_trace_buf[idx++] = hex[(lr >> i) & 0xf];
    static const char msg3[] = " UFSR=0x";
    for (unsigned i = 0; i < sizeof(msg3)-1 && idx < RSC_TRACE_BUF_SIZE-1; i++)
        rsc_trace_buf[idx++] = msg3[i];
    for (int i = 12; i >= 0 && idx < RSC_TRACE_BUF_SIZE-1; i -= 4)
        rsc_trace_buf[idx++] = hex[(ufsr >> i) & 0xf];
    if (idx < RSC_TRACE_BUF_SIZE-1) rsc_trace_buf[idx++] = '\\n';
    rsc_trace_buf[idx] = '\\0';
    trace_idx = idx;
    while(1) { __NOP(); }
}
"""

new_usage_fault = """/* UsageFault: naked wrapper passes the active exception frame to C. */
__attribute__((naked)) void UsageFault_Handler(void) {
    __asm volatile(
        "tst lr, #4\\n"
        "ite eq\\n"
        "mrseq r0, msp\\n"
        "mrsne r0, psp\\n"
        "mov r1, lr\\n"
        "b UsageFault_Handler_C\\n"
    );
}

void UsageFault_Handler_C(uint32_t *frame, uint32_t exc_return) {
    uint32_t lr = frame[5];
    uint32_t pc = frame[6];
    uint32_t psr = frame[7];
    uint32_t cfsr = *(volatile uint32_t *)0xE000ED28;

    extern volatile uint32_t trace_idx;
    uint32_t idx = trace_idx;
    static const char hex[] = "0123456789abcdef";

    #define UF_WRITE_STR(s) do { \\
        for (unsigned _i = 0; _i < sizeof(s)-1 && idx < RSC_TRACE_BUF_SIZE-1; _i++) \\
            rsc_trace_buf[idx++] = s[_i]; \\
    } while(0)
    #define UF_WRITE_HEX32(v) do { \\
        for (int _i = 28; _i >= 0 && idx < RSC_TRACE_BUF_SIZE-1; _i -= 4) \\
            rsc_trace_buf[idx++] = hex[((v) >> _i) & 0xf]; \\
    } while(0)

    UF_WRITE_STR("CM33: USAGE FAULT PC=0x");
    UF_WRITE_HEX32(pc);
    UF_WRITE_STR(" LR=0x");
    UF_WRITE_HEX32(lr);
    UF_WRITE_STR(" XPSR=0x");
    UF_WRITE_HEX32(psr);
    UF_WRITE_STR(" CFSR=0x");
    UF_WRITE_HEX32(cfsr);
    UF_WRITE_STR(" EXC_RETURN=0x");
    UF_WRITE_HEX32(exc_return);
    if (idx < RSC_TRACE_BUF_SIZE-1) rsc_trace_buf[idx++] = '\\n';
    rsc_trace_buf[idx] = '\\0';
    trace_idx = idx;
    while(1) { __NOP(); }

    #undef UF_WRITE_STR
    #undef UF_WRITE_HEX32
}
"""

if old_usage_fault in s and "UsageFault_Handler_C(uint32_t *frame" not in s:
    s = s.replace(old_usage_fault, new_usage_fault)

s = s.replace(
    '#include "rpmsg_env.h"\n',
    '#include "rpmsg_env.h"\n#include "fsl_mu.h"\n',
)
s = s.replace(
    "int main(int argc, const char* argv[]) {\n"
    "  BOARD_InitHardware();\n"
    "  copyResourceTable();\n",
    "int main(int argc, const char* argv[]) {\n"
    "  BOARD_InitHardware();\n"
    "  MU_DisableInterrupts(RPMSG_LITE_M33_A55_MU, (uint32_t)kMU_Rx0FullInterruptEnable << RPMSG_MU_CHANNEL);\n"
    "  NVIC_ClearPendingIRQ(RPMSG_LITE_M33_A55_MU_IRQn);\n"
    "  NVIC_DisableIRQ(RPMSG_LITE_M33_A55_MU_IRQn);\n"
    "  copyResourceTable();\n",
)

breadcrumbs = {
    "  env_init();\n": '  trace_write("CM33: rpmsg init env\\n", sizeof("CM33: rpmsg init env\\n") - 1);\n  env_init();\n  trace_write("CM33: rpmsg init remote\\n", sizeof("CM33: rpmsg init remote\\n") - 1);\n',
    "  if (service.instance == nullptr) {\n": '  trace_write("CM33: rpmsg init remote done\\n", sizeof("CM33: rpmsg init remote done\\n") - 1);\n  if (service.instance == nullptr) {\n',
    "  while (0 == rpmsg_lite_wait_for_link_up(service.instance, RL_MS_PER_INTERVAL)) {\n": '  trace_write("CM33: rpmsg wait link\\n", sizeof("CM33: rpmsg wait link\\n") - 1);\n  while (0 == rpmsg_lite_wait_for_link_up(service.instance, RL_MS_PER_INTERVAL)) {\n',
    "  service.endpoint = rpmsg_lite_create_ept(\n": '  trace_write("CM33: rpmsg create ept\\n", sizeof("CM33: rpmsg create ept\\n") - 1);\n  service.endpoint = rpmsg_lite_create_ept(\n',
    "  int32_t status = rpmsg_ns_announce(\n": '  trace_write("CM33: rpmsg announce\\n", sizeof("CM33: rpmsg announce\\n") - 1);\n  int32_t status = rpmsg_ns_announce(\n',
    "  ET_LOG(Info, \"RPMsg endpoint '%s' ready\", kRpmsgEndpointName);\n": '  trace_write("CM33: rpmsg ready\\n", sizeof("CM33: rpmsg ready\\n") - 1);\n  ET_LOG(Info, "RPMsg endpoint \'%s\' ready", kRpmsgEndpointName);\n',
}
for old, new in breadcrumbs.items():
    if old in s and new not in s:
        s = s.replace(old, new, 1)

s = s.replace(
    "  NVIC_SetPriority(ML_IRQn, 5);\n"
    "  NVIC_EnableIRQ(ML_IRQn);\n"
    "  trace_write(\"CM33: NPU IRQ enabled\\n\", 22);\n",
    "  NVIC_SetPriority(ML_IRQn, 5);\n"
    "  NVIC_ClearPendingIRQ(ML_IRQn);\n"
    "  NVIC_DisableIRQ(ML_IRQn);\n"
    "  trace_write(\"CM33: NPU IRQ deferred\\n\", sizeof(\"CM33: NPU IRQ deferred\\n\") - 1);\n",
)
s = s.replace(
    "    bool model_ok = run_model(ctx, model_pte);\n",
    "    NVIC_ClearPendingIRQ(ML_IRQn);\n"
    "    NVIC_EnableIRQ(ML_IRQn);\n"
    "    bool model_ok = run_model(ctx, model_pte);\n"
    "    NVIC_DisableIRQ(ML_IRQn);\n",
)

p.write_text(s)
PYRUNNER

rm -rf release

cmake --preset release
cmake --build release

cp -f "release/executorch_runner_cm33.elf" "${runner_output_dir}/"
