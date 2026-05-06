#!/usr/bin/env python3

import os
import signal
import sys
from pathlib import Path


def enabled(value: str) -> bool:
    return value.strip().lower() in {"yes", "y", "true", "1", "on"}


def wait_forever() -> None:
    signal.pause()


def main() -> None:
    if not enabled(os.environ.get("VISUALIZE_PTE_MODEL", "NO")):
        print("PTE Model Explorer disabled; set VISUALIZE_PTE_MODEL=yes at topo clone time to enable it.")
        sys.stdout.flush()
        wait_forever()

    from flask import redirect, request
    from model_explorer import config as model_explorer_config
    from model_explorer import server as model_explorer_server
    from model_explorer import visualize_from_config
    from model_explorer.config import ModelSource
    from pte_adapter_model_explorer.main import PTEAdapter

    model_dir = Path(os.environ.get("MODEL_DIR", "/models/mv2-imx93")).resolve()
    pte_files = sorted(model_dir.glob("*.pte"))
    if not pte_files:
        raise FileNotFoundError(f"No .pte model found in {model_dir}")

    model_file = pte_files[0]
    tosa_files = sorted(model_dir.rglob("*.tosa"))
    settings = {"delegate_file_paths": [str(path) for path in tosa_files]}

    explorer_config = model_explorer_config()
    graphs = PTEAdapter().convert(model_path=str(model_file), settings=settings)
    graphs_index = len(explorer_config.graphs_list)
    explorer_config.graphs_list.append(graphs)

    model_source: ModelSource = {
        "url": f"graphs://{model_file.stem}/{graphs_index}",
    }
    explorer_config.model_sources.append(model_source)

    original_send_from_directory = model_explorer_server.send_from_directory

    def send_preloaded_index(directory, path, *args, **kwargs):
        if (
            request.path == "/"
            and path == "index.html"
            and "data" not in request.args
            and explorer_config.has_data_to_encode_in_url()
        ):
            return redirect(f"/?data={explorer_config.to_url_param_value()}", code=302)
        return original_send_from_directory(directory, path, *args, **kwargs)

    model_explorer_server.send_from_directory = send_preloaded_index

    host = os.environ.get("MODEL_EXPLORER_HOST", "0.0.0.0")
    port = int(os.environ.get("MODEL_EXPLORER_PORT", "8080"))
    visualize_from_config(
        explorer_config,
        host=host,
        port=port,
        no_open_in_browser=True,
    )


if __name__ == "__main__":
    main()
