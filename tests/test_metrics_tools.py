import json
import subprocess
import sys
from pathlib import Path

from sim.rtl_hash import digest, rtl_sha256, source_files

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import update_metrics  # noqa: E402


def test_hash_covers_files_listed_in_info_yaml():
    files = source_files()
    assert "rtl/tt_um_neurochip_snn.v" in files and "rtl/aer_top.v" in files
    assert all((ROOT / f).exists() for f in files)
    assert rtl_sha256() == digest((f, (ROOT / f).read_bytes()) for f in files)


def test_hash_changes_when_rtl_content_changes():
    files = source_files()
    base = digest((f, (ROOT / f).read_bytes()) for f in files)
    altered = digest((f, (ROOT / f).read_bytes() + (b"// x" if i == 0 else b"")) for i, f in enumerate(files))
    assert base != altered


def test_metrics_json_has_freshness_stamps():
    m = json.loads((ROOT / "docs" / "metrics.json").read_text(encoding="utf-8"))
    assert len(m["asic"]["rtl_sha256"]) == 64 and len(m["fpga"]["rtl_sha256"]) == 64
    assert m["asic"]["signoff_commit"]


def test_parse_fpga_reads_synth_and_pnr_reports(tmp_path):
    (tmp_path / "synth_ice40.rpt").write_text(
        "7. Printing statistics.\n\n   1122 cells\n      142   SB_DFFER\n       26   SB_DFFES\n"
        "        4   SB_DFFR\n      641   SB_LUT4\n      286   SB_CARRY\n")
    (tmp_path / "synth_ecp5.rpt").write_text(
        "7. Printing statistics.\n\n      469   LUT4\n      181   TRELLIS_FF\n      160   CCU2C\n")
    (tmp_path / "pnr_ice40.rpt").write_text(
        "Info: ICESTORM_LC:   841/ 1280    65%\n"
        "Info: Max frequency for clock 'clk': 94.73 MHz (PASS at 12.00 MHz)\n")
    (tmp_path / "pnr_ecp5.rpt").write_text(
        "Info: TRELLIS_COMB:   951/24288     3%\n"
        "Info: Max frequency for clock 'clk': 95.51 MHz (PASS at 25.00 MHz)\n")
    r = update_metrics.parse_fpga(tmp_path)
    assert r["ice40"] == {"lut4": 641, "ffs": 172, "lcs": "841/1280 (65%)", "fmax_mhz": 94.73, "target_mhz": 12.0, "errors": 0}
    assert r["ecp5"]["lut4"] == 469 and r["ecp5"]["ccu2c"] == 160 and r["ecp5"]["ffs"] == 181
    assert r["ecp5"]["util"] == "3%" and r["ecp5"]["errors"] == 0


def test_parse_fpga_flags_timing_failure(tmp_path):
    for n, body in {
        "synth_ice40.rpt": "Printing statistics.\n 1 cells\n 1 SB_LUT4\n",
        "synth_ecp5.rpt": "Printing statistics.\n 1 LUT4\n 1 TRELLIS_FF\n 1 CCU2C\n",
        "pnr_ice40.rpt": "ICESTORM_LC: 1/ 1280 0%\nMax frequency for clock 'c': 8.00 MHz (FAIL at 12.00 MHz)\n",
        "pnr_ecp5.rpt": "TRELLIS_COMB: 1/24288 0%\nMax frequency for clock 'c': 30.00 MHz (PASS at 25.00 MHz)\n",
    }.items():
        (tmp_path / n).write_text(body)
    r = update_metrics.parse_fpga(tmp_path)
    assert r["ice40"]["errors"] == 1 and r["ecp5"]["errors"] == 0
