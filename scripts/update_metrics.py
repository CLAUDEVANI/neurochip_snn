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


def _read_report(path: Path) -> str:
    if not path.exists():
        raise SystemExit(
            f"Relatório não encontrado: {path}. Rode `./neurochip_snn.sh pnr-all` antes."
        )
    return path.read_text(encoding="utf-8", errors="replace")


def _final_block(text: str) -> str:
    return text.rsplit("Printing statistics", 1)[-1]


def _count(rx: str, text: str, label: str = "") -> int:
    m = re.findall(rx, text)
    if not m:
        desc = f" ({label})" if label else ""
        raise SystemExit(f"Campo não encontrado no relatório de síntese{desc}: padrão `{rx}`.")
    return int(m[-1])


def _fmax(report: str, label: str = "") -> tuple[float, str, float]:
    m = re.findall(
        r"Max frequency for clock '[^']*': ([\d.]+) MHz \((PASS|FAIL) at ([\d.]+) MHz\)",
        report,
    )
    if not m:
        desc = f" ({label})" if label else ""
        raise SystemExit(
            f"Relatório de PnR{desc} sem linha 'Max frequency' (o place & route terminou?)."
        )
    fmax, status, target = m[-1]
    return float(fmax), status, float(target)


def _write_json_atomic(path: Path, data: dict) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def parse_fpga(build: Path) -> dict:
    s_ice = _final_block(_read_report(build / "synth_ice40.rpt"))
    s_ecp = _final_block(_read_report(build / "synth_ecp5.rpt"))
    p_ice = _read_report(build / "pnr_ice40.rpt")
    p_ecp = _read_report(build / "pnr_ecp5.rpt")

    f_ice, st_ice, tg_ice = _fmax(p_ice, "iCE40")
    f_ecp, st_ecp, tg_ecp = _fmax(p_ecp, "ECP5")

    lcs_matches = re.findall(r"ICESTORM_LC:\s+(\d+)/\s*(\d+)\s+(\d+)%", p_ice)
    if not lcs_matches:
        raise SystemExit("Relatório pnr_ice40.rpt sem linha 'ICESTORM_LC'.")
    lcs = lcs_matches[-1]

    util_matches = re.findall(r"TRELLIS_COMB:\s+\d+/\s*\d+\s+(\d+)%", p_ecp)
    if not util_matches:
        raise SystemExit("Relatório pnr_ecp5.rpt sem linha 'TRELLIS_COMB'.")
    util = util_matches[-1]

    return {
        "ice40": {
            "lut4": _count(r"(\d+)\s+SB_LUT4", s_ice, "iCE40 SB_LUT4"),
            "ffs": sum(int(x) for x in re.findall(r"(\d+)\s+SB_DFF\w*", s_ice)),
            "lcs": f"{lcs[0]}/{lcs[1]} ({lcs[2]}%)",
            "fmax_mhz": f_ice,
            "target_mhz": tg_ice,
            "errors": 0 if st_ice == "PASS" and "ERROR:" not in p_ice else 1,
        },
        "ecp5": {
            "lut4": _count(r"(\d+)\s+LUT4", s_ecp, "ECP5 LUT4"),
            "ccu2c": _count(r"(\d+)\s+CCU2C", s_ecp, "ECP5 CCU2C"),
            "ffs": _count(r"(\d+)\s+TRELLIS_FF", s_ecp, "ECP5 TRELLIS_FF"),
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