"""Impressão digital (SHA-256) do RTL listado em info.yaml -> source_files.

Serve para detectar quando métricas (ASIC/FPGA) foram geradas com um RTL diferente do atual.
"""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def source_files(root: Path = ROOT):
    text = (root / "info.yaml").read_text(encoding="utf-8")
    return re.findall(r'^\s*-\s*"(rtl/[^"]+\.v)"', text, flags=re.MULTILINE)


def digest(named_contents) -> str:
    h = hashlib.sha256()
    for name, content in named_contents:
        h.update(name.encode() + b"\0" + content + b"\0")
    return h.hexdigest()


def rtl_sha256(root: Path = ROOT) -> str:
    return digest((f, (root / f).read_bytes()) for f in source_files(root))
