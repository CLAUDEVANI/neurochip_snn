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


def test_parse_fpga_reads_yosys_071_number_first_format(tmp_path):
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
        "synth_ice40.rpt": "Printing statistics.\n 1 cells\n 1 SB_DFFR\n 1 SB_LUT4\n",
        "synth_ecp5.rpt": "Printing statistics.\n 1 LUT4\n 1 TRELLIS_FF\n 1 CCU2C\n",
        "pnr_ice40.rpt": "ICESTORM_LC: 1/ 1280 0%\nMax frequency for clock 'c': 8.00 MHz (FAIL at 12.00 MHz)\n",
        "pnr_ecp5.rpt": "TRELLIS_COMB: 1/24288 0%\nMax frequency for clock 'c': 30.00 MHz (PASS at 25.00 MHz)\n",
    }.items():
        (tmp_path / n).write_text(body)
    r = update_metrics.parse_fpga(tmp_path)
    assert r["ice40"]["errors"] == 1 and r["ecp5"]["errors"] == 0


# ---------------------------------------------------------------------------------------------
# Formato REAL do Yosys 0.52 ("NOME  N", nome primeiro) -- trechos do log de pnr-all do projeto.
# Regressão: o parser antigo lia o número da linha de cima (SB_LUT4 virava 11 = contagem de SB_DFFR).
# ---------------------------------------------------------------------------------------------
YOSYS052_ICE40 = """
6.48. Printing statistics.

=== tt_um_neurochip_snn ===

   Number of cells:               1119
     $scopeinfo                     14
     SB_CARRY                      286
     SB_DFFER                      144
     SB_DFFES                       26
     SB_DFFR                        11
     SB_LUT4                       638

7. Printing statistics.

=== tt_um_neurochip_snn ===

   Number of cells:               1119
     $scopeinfo                     14
     SB_CARRY                      286
     SB_DFFER                      144
     SB_DFFES                       26
     SB_DFFR                        11
     SB_LUT4                       638

End of script. Logfile hash: 6019473ef3, CPU: user 2.52s system 0.18s, MEM: 31.86 MB peak
"""

YOSYS052_ECP5 = """
7. Printing statistics.

=== tt_um_neurochip_snn ===

   Number of cells:                847
     $scopeinfo                     14
     CCU2C                         160
     LUT4                          469
     PFUMX                          23
     TRELLIS_FF                    181

End of script. Logfile hash: 037c502eb9, CPU: user 2.62s system 0.03s, MEM: 45.14 MB peak
"""

NEXTPNR_ICE40 = """
Info: Device utilisation:
Info: \t         ICESTORM_LC:     822/   1280    64%
Info: Max frequency for clock 'clk$SB_IO_IN_$glb_clk': 92.34 MHz (PASS at 12.00 MHz)
Info: Routing complete.
Info: Max frequency for clock 'clk$SB_IO_IN_$glb_clk': 85.49 MHz (PASS at 12.00 MHz)
29 warnings, 0 errors
"""

NEXTPNR_ECP5 = """
Info: Device utilisation:
Info: \t        TRELLIS_COMB:     951/  24288     3%
Info: Max frequency for clock '$glbnet$clk$TRELLIS_IO_IN': 101.90 MHz (PASS at 25.00 MHz)
Info: Max frequency for clock '$glbnet$clk$TRELLIS_IO_IN': 97.58 MHz (PASS at 25.00 MHz)
29 warnings, 0 errors
"""


def test_parse_fpga_reads_yosys_052_name_first_format(tmp_path):
    (tmp_path / "synth_ice40.rpt").write_text(YOSYS052_ICE40)
    (tmp_path / "synth_ecp5.rpt").write_text(YOSYS052_ECP5)
    (tmp_path / "pnr_ice40.rpt").write_text(NEXTPNR_ICE40)
    (tmp_path / "pnr_ecp5.rpt").write_text(NEXTPNR_ECP5)
    r = update_metrics.parse_fpga(tmp_path)
    assert r["ice40"] == {"lut4": 638, "ffs": 181, "lcs": "822/1280 (64%)",
                          "fmax_mhz": 85.49, "target_mhz": 12.0, "errors": 0}   # Fmax final (pós-roteamento)
    assert r["ecp5"] == {"lut4": 469, "ccu2c": 160, "ffs": 181, "util": "3%",
                         "fmax_mhz": 97.58, "target_mhz": 25.0, "errors": 0}


def test_cell_count_never_reads_the_number_of_the_previous_line():
    text = "     SB_DFFR                        11\n     SB_LUT4                       638\n"
    assert update_metrics._cell_count("SB_LUT4", text) == 638
    assert update_metrics._cell_count("SB_DFFR", text) == 11
    assert update_metrics._cells_sum("SB_DFF", text) == 11


def test_parse_fpga_fails_loudly_on_unknown_format(tmp_path):
    import pytest
    (tmp_path / "synth_ice40.rpt").write_text("Printing statistics.\n nada reconhecivel\n")
    (tmp_path / "synth_ecp5.rpt").write_text(YOSYS052_ECP5)
    (tmp_path / "pnr_ice40.rpt").write_text(NEXTPNR_ICE40)
    (tmp_path / "pnr_ecp5.rpt").write_text(NEXTPNR_ECP5)
    with pytest.raises(SystemExit):
        update_metrics.parse_fpga(tmp_path)   # melhor abortar do que gravar números errados no metrics.json
