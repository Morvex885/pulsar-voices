#!/usr/bin/env python3
"""Экспорт доверенного чекпойнта Piper v1.8.0 через legacy-экспортёр TorchScript."""

import argparse
import functools
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--output-file", required=True, type=Path)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    if not args.checkpoint.is_file():
        parser.error(f"Нет чекпойнта: {args.checkpoint}")
    if os.path.lexists(args.output_file):
        parser.error(f"Файл вывода уже существует: {args.output_file}")

    import torch
    from piper.train import export_onnx

    args.output_file.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".onnx-", dir=args.output_file.parent) as tmp:
        staging = Path(tmp) / args.output_file.name
        argv, exporter = sys.argv, torch.onnx.export
        sys.argv = [argv[0], "--checkpoint", str(args.checkpoint), "--output-file", str(staging)]
        if args.debug:
            sys.argv.append("--debug")
        # В Torch >= 2.9 dynamo включён по умолчанию и не экспортирует этот VITS.
        torch.onnx.export = functools.partial(exporter, dynamo=False)
        try:
            export_onnx.main()
        finally:
            torch.onnx.export, sys.argv = exporter, argv
        # Атомарно публикуем готовый файл без перезаписи даже при параллельном экспорте.
        os.link(staging, args.output_file)
    print(f"ONNX: {args.output_file}")


if __name__ == "__main__":
    main()
