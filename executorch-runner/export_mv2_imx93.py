#!/usr/bin/env python3

import os
from pathlib import Path
from types import SimpleNamespace

import torch
from examples.arm import aot_arm_compiler as aot
from executorch.backends.arm.util._factory import create_partitioner
from executorch.exir import (
    EdgeCompileConfig,
    ExecutorchBackendConfig,
    to_edge_transform_and_lower,
)
from executorch.extension.export_util.utils import save_pte_program


_QUANTIZED_DECOMPOSED_LIB = torch.library.Library(
    "quantized_decomposed", "FRAGMENT"
)


def register_quantized_out_schemas() -> None:
    existing = set(torch.ops.quantized_decomposed.quantize_per_tensor.overloads())
    if "out" not in existing:
        _QUANTIZED_DECOMPOSED_LIB.define(
            "quantize_per_tensor.out("
            "Tensor input, float scale, int zero_point, int quant_min, "
            "int quant_max, ScalarType dtype, *, Tensor(a!) out) -> Tensor(a!)"
        )

    existing = set(torch.ops.quantized_decomposed.dequantize_per_tensor.overloads())
    if "out" not in existing:
        _QUANTIZED_DECOMPOSED_LIB.define(
            "dequantize_per_tensor.out("
            "Tensor input, float scale, int zero_point, int quant_min, "
            "int quant_max, ScalarType dtype, *, ScalarType? out_dtype=None, "
            "Tensor(a!) out) -> Tensor(a!)"
        )


def main() -> None:
    register_quantized_out_schemas()

    output_dir = Path("/workspace/build/mv2-imx93")
    intermediates_dir = output_dir / "intermediates"
    output_file = output_dir / "mv2_ethosu65_256.pte"

    output_dir.mkdir(parents=True, exist_ok=True)
    intermediates_dir.mkdir(parents=True, exist_ok=True)

    args = SimpleNamespace(
        model_name="mv2",
        model_input=None,
        delegate=True,
        quantize=True,
        calibration_data=None,
        target="ethos-u65-256",
        system_config="Ethos_U65_High_End",
        memory_mode="Shared_Sram",
        config="Arm/vela.ini",
        enable_debug_mode=None,
        direct_drive=False,
        intermediates=str(intermediates_dir),
        strict_export=False,
    )
    aot.args = args

    original_model, example_inputs = aot.get_model_and_inputs_from_name(
        args.model_name, args.model_input
    )
    calibration_samples = aot.load_calibration_samples(
        args.calibration_data, example_inputs
    )
    model = original_model.eval()

    exported_program = torch.export.export(
        model, example_inputs, strict=args.strict_export
    )
    model = exported_program.module()
    for node in list(model.graph.nodes):
        if (
            node.op == "call_module"
            and str(node.target) == "_guards_fn"
            and len(node.users) == 0
        ):
            model.graph.erase_node(node)
    model.graph.lint()
    model.recompile()

    model_name = os.path.basename(os.path.splitext(args.model_name)[0])
    torch.export.save(
        exported_program,
        f"{args.intermediates}/{model_name}_exported_program.pt2",
        pickle_protocol=5,
    )

    compile_spec = aot._get_compile_spec(args)
    _, exported_program = aot.quantize_model(
        model,
        example_inputs,
        compile_spec,
        args.model_name,
        args.strict_export,
        aot.QuantMode.INT8,
        calibration_samples,
    )
    partitioner = create_partitioner(compile_spec)
    edge = to_edge_transform_and_lower(
        exported_program,
        partitioner=[partitioner],
        compile_config=EdgeCompileConfig(
            _check_ir_validity=False,
        ),
    )

    aot.dump_delegation_info(edge, args.intermediates)

    exec_prog = edge.to_executorch(
        config=ExecutorchBackendConfig(extract_delegate_segments=False)
    )
    save_pte_program(exec_prog, str(output_file))
    print(f"PTE file saved as {output_file}")


if __name__ == "__main__":
    main()
