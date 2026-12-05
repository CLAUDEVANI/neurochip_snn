#!/usr/bin/env python3
"""Atualiza docs/metrics.json a partir dos relatórios de síntese/PnR em build/.

Uso:
  ./neurochip_snn.sh pnr-all                 # gera build/synth_*.rpt e build/pnr_*.rpt
  python3 scripts/update_metrics.py          # atualiza a seção "fpga" e carimba o hash do RTL

Depois de reendurecer o ASIC no OpenLane e atualizar manualmente a seção "asic" do JSON:
  python3 scripts/update_metrics.py --asic-signed-off   # carimba o hash do RTL do signoff ASIC

O dashboard compara esses hashes com o RTL atual e avisa quando as métricas estão defasadas.
"""
import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from sim.rtl_hash import rtl_sha256  # noqa: E402

METRICS_PATH = ROOT / "docs" / "metrics.json"


def _final_block(text: str) -> str:
    return text.rsplit("Printing statistics", 1)[-1]


def _cell_pairs(name_rx: str, text: str):
    """Pares (nome, quantidade) das linhas do `stat` do Yosys.

    Aceita os dois formatos já vistos: "NOME  N" (Yosys 0.52) e "N  NOME" (Yosys 0.71).
    A linha é ancorada e só espaços/tabs separam os campos: com \\s o número da linha
    anterior seria lido como se fosse da linha seguinte.
    """
    pat = rf"^[ \t]*(?:(\d+)[ \t]+({name_rx})|({name_rx})[ \t]+(\d+))[ \t]*$"
    out = []
    for n1, name1, name2, n2 in re.findall(pat, text, flags=re.MULTILINE):
        out.append((name1 or name2, int(n1 or n2)))
    return out


def _cell_count(name: str, text: str):
    """Quantidade do tipo de célula ``name`` (valor da última ocorrência)."""
    pairs = _cell_pairs(re.escape(name), text)
    return pairs[-1][1] if pairs else None


def _cells_sum(prefix: str, text: str):
    """Soma das quantidades dos tipos de célula que começam com ``prefix`` (ex.: SB_DFF*)."""
    pairs = _cell_pairs(rf"{re.escape(prefix)}\w*", text)
    return sum(n for _, n in pairs) if pairs else None


def _require(name: str, value):
    if value is None:
        raise SystemExit(
            f"Não foi possível ler '{name}' dos relatórios de síntese (formato inesperado do Yosys?)"
        )
    return value


def _fmax(report: str):
    m = re.findall(
        r"Max frequency for clock '[^']*': ([\d.]+) MHz \((PASS|FAIL) at ([\d.]+) MHz\)",
        report,
    )
    if not m:
        raise SystemExit(
            "Relatório de PnR sem linha 'Max frequency' (o place & route terminou?)"
        )
    fmax, status, target = m[-1]
    return float(fmax), status, float(target)


def _write_json_atomic(path: Path, payload: dict) -> None:
    """Grava JSON via arquivo temporário no mesmo diretório + os.replace."""
    data = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def parse_fpga(build: Path) -> dict:
    s_ice = _final_block((build / "synth_ice40.rpt").read_text(encoding="utf-8"))
    s_ecp = _final_block((build / "synth_ecp5.rpt").read_text(encoding="utf-8"))
    p_ice = (build / "pnr_ice40.rpt").read_text(encoding="utf-8")
    p_ecp = (build / "pnr_ecp5.rpt").read_text(encoding="utf-8")

    f_ice, st_ice, tg_ice = _fmax(p_ice)
    f_ecp, st_ecp, tg_ecp = _fmax(p_ecp)
    lcs = re.findall(r"ICESTORM_LC:\s+(\d+)/\s*(\d+)\s+(\d+)%", p_ice)[-1]
    util = re.findall(r"TRELLIS_COMB:\s+\d+/\s*\d+\s+(\d+)%", p_ecp)[-1]
    return {
        "ice40": {
            "lut4": _require("iCE40 SB_LUT4", _cell_count("SB_LUT4", s_ice)),
            "ffs": _require("iCE40 SB_DFF*", _cells_sum("SB_DFF", s_ice)),
            "lcs": f"{lcs[0]}/{lcs[1]} ({lcs[2]}%)",
            "fmax_mhz": f_ice,
            "target_mhz": tg_ice,
            "errors": 0 if st_ice == "PASS" and "ERROR:" not in p_ice else 1,
        },
        "ecp5": {
            "lut4": _require("ECP5 LUT4", _cell_count("LUT4", s_ecp)),
            "ccu2c": _require("ECP5 CCU2C", _cell_count("CCU2C", s_ecp)),
            "ffs": _require("ECP5 TRELLIS_FF", _cell_count("TRELLIS_FF", s_ecp)),
            "util": f"{util}%",
            "fmax_mhz": f_ecp,
            "target_mhz": tg_ecp,
            "errors": 0 if st_ecp == "PASS" and "ERROR:" not in p_ecp else 1,
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--build-dir", default=str(ROOT / "build"))
    ap.add_argument(
        "--asic-signed-off",
        action="store_true",
        help="carimba o hash do RTL atual na seção asic (use após reendurecer no OpenLane)",
    )
    ap.add_argument(
        "--toolchain",
        default="",
        help='texto livre com as versões usadas, ex.: "yosys 0.4x / nextpnr 0.7"',
    )
    args = ap.parse_args()

    if not METRICS_PATH.exists():
        raise SystemExit(f"Arquivo de métricas não encontrado: {METRICS_PATH}")

    metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8"))
    current = rtl_sha256()

    if args.asic_signed_off:
        metrics["asic"]["rtl_sha256"] = current
        print("ASIC: hash do RTL do signoff atualizado ->", current[:16])
    else:
        metrics["fpga"].update(parse_fpga(Path(args.build_dir)))
        metrics["fpga"]["rtl_sha256"] = current
        if args.toolchain:
            metrics["fpga"]["toolchain"] = args.toolchain
        print("FPGA: métricas atualizadas ->", json.dumps(metrics["fpga"], ensure_ascii=False))

    _write_json_atomic(METRICS_PATH, metrics)


if __name__ == "__main__":
    main()
