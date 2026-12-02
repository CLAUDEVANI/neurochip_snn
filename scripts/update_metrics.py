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
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sim.rtl_hash import rtl_sha256  # noqa: E402

METRICS_PATH = ROOT / "docs" / "metrics.json"


def _final_block(text: str) -> str:
    return text.rsplit("Printing statistics", 1)[-1]


def _count(rx: str, text: str):
    m = re.findall(rx, text)
    return int(m[-1]) if m else None


def _fmax(report: str):
    m = re.findall(r"Max frequency for clock '[^']*': ([\d.]+) MHz \((PASS|FAIL) at ([\d.]+) MHz\)", report)
    if not m:
        raise SystemExit("Relatório de PnR sem linha 'Max frequency' (o place & route terminou?)")
    fmax, status, target = m[-1]
    return float(fmax), status, float(target)


def parse_fpga(build: Path) -> dict:
    s_ice = _final_block((build / "synth_ice40.rpt").read_text())
    s_ecp = _final_block((build / "synth_ecp5.rpt").read_text())
    p_ice = (build / "pnr_ice40.rpt").read_text()
    p_ecp = (build / "pnr_ecp5.rpt").read_text()

    f_ice, st_ice, tg_ice = _fmax(p_ice)
    f_ecp, st_ecp, tg_ecp = _fmax(p_ecp)
    lcs = re.findall(r"ICESTORM_LC:\s+(\d+)/\s*(\d+)\s+(\d+)%", p_ice)[-1]
    util = re.findall(r"TRELLIS_COMB:\s+\d+/\s*\d+\s+(\d+)%", p_ecp)[-1]
    return {
        "ice40": {
            "lut4": _count(r"(\d+)\s+SB_LUT4", s_ice),
            "ffs": sum(int(x) for x in re.findall(r"(\d+)\s+SB_DFF\w*", s_ice)),
            "lcs": f"{lcs[0]}/{lcs[1]} ({lcs[2]}%)",
            "fmax_mhz": f_ice,
            "target_mhz": tg_ice,
            "errors": 0 if st_ice == "PASS" and "ERROR:" not in p_ice else 1,
        },
        "ecp5": {
            "lut4": _count(r"(\d+)\s+LUT4", s_ecp),
            "ccu2c": _count(r"(\d+)\s+CCU2C", s_ecp),
            "ffs": _count(r"(\d+)\s+TRELLIS_FF", s_ecp),
            "util": f"{util}%",
            "fmax_mhz": f_ecp,
            "target_mhz": tg_ecp,
            "errors": 0 if st_ecp == "PASS" and "ERROR:" not in p_ecp else 1,
        },
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-dir", default=str(ROOT / "build"))
    ap.add_argument("--asic-signed-off", action="store_true",
                    help="carimba o hash do RTL atual na seção asic (use após reendurecer no OpenLane)")
    ap.add_argument("--toolchain", default="",
                    help='texto livre com as versões usadas, ex.: "yosys 0.4x / nextpnr 0.7"')
    args = ap.parse_args()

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

    METRICS_PATH.write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
