#!/usr/bin/env python3
"""Gera o relatório técnico executivo em PDF (WeasyPrint) a partir de docs/metrics.json."""
import argparse
import hashlib
import html as html_lib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from sim.rtl_hash import rtl_sha256  # noqa: E402

REPORT_VERSION = "v1.0.0"


def br(x: float, nd: int = 2) -> str:
    return f"{x:.{nd}f}".replace(".", ",")


def br_int(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def sha256_file(path: Path) -> str:
    if not path.exists():
        return "arquivo-não-encontrado"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _esc(val: object) -> str:
    return html_lib.escape(str(val))


def _img_block(path: Path, alt: str) -> str:
    if not path.exists():
        return f'<div class="warn">Imagem não encontrada: <code>{_esc(path.name)}</code>.</div>'
    return f'<div class="img-box"><img src="{_esc(path.as_uri())}" alt="{_esc(alt)}"></div>'


def _fpga_status(entry: dict) -> str:
    status = "Aprovado" if entry["errors"] == 0 else "Falha de timing"
    return f"{br(entry['fmax_mhz'])} MHz ({status} a {entry['target_mhz']:.0f} MHz)"


def build_html(metrics: dict, rtl_hash: str, version: str = REPORT_VERSION) -> str:
    asic = metrics["asic"]
    ice = metrics["fpga"]["ice40"]
    ecp = metrics["fpga"]["ecp5"]

    asic_stale = asic.get("rtl_sha256") != rtl_hash
    fpga_stale = metrics["fpga"].get("rtl_sha256") != rtl_hash
    signoff_date = _esc(asic.get("signoff_date", "?"))
    signoff_commit = _esc(asic.get("signoff_commit", "?"))
    asic_tag = f" — RTL de {signoff_date}" if asic_stale else ""

    stale_html = ""
    if asic_stale:
        stale_html += (
            f'<div class="warn"><strong>Atenção:</strong> as métricas ASIC (área, células, DRC e temporização) '
            f'são do signoff de {signoff_date} (commit {signoff_commit}). O RTL foi alterado depois '
            f'(sincronizador 2-FF, árbitro round-robin e telemetria de pesos) e o ASIC ainda não foi reendurecido.</div>'
        )
    if fpga_stale:
        stale_html += (
            '<div class="warn"><strong>Atenção:</strong> as métricas FPGA foram geradas com um RTL diferente do atual.</div>'
        )

    artifacts = [
        ("Leiaute GDSII (PNG)", ROOT / "docs/gds_die_layout.png"),
        ("Esquema PCB Rev 1.1 (SVG)", ROOT / "docs/esquema_eletronico_snn.svg"),
        ("Bitstream FPGA iCE40", ROOT / "build/neurochip_ice40.bin"),
        ("Bitstream FPGA ECP5", ROOT / "build/neurochip_ecp5.bit"),
        ("Pacote Tiny Tapeout 1×2", ROOT / "build/tt_submission_1x2.tar.gz"),
        ("GDSII Sky130", ROOT / "build/gds_artifacts/neurochip-snn-gdsii/tt_um_neurochip_snn.gds"),
    ]

    rows = "\n".join(
        f"<tr><td>{_esc(name)}</td><td><code>{_esc(p.name)}</code></td>"
        f"<td class='hash'><code>{_esc(sha256_file(p))}</code></td></tr>"
        for name, p in artifacts
    )

    ver_esc = _esc(version)
    gds_html = _img_block(ROOT / "docs/gds_die_layout.png", "Leiaute Físico GDSII Sky130")
    pcb_html = _img_block(ROOT / "docs/esquema_eletronico_snn.svg", "Esquema PCB Rev 1.1")

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<style>
  @page {{
    size: A4;
    margin: 18mm 14mm 18mm 14mm;
    @bottom-left {{
      content: "NeuroChip SNN ({ver_esc}) — Relatório Técnico de Aprovação e Hardware";
      font-family: sans-serif;
      font-size: 8pt;
      color: #64748B;
    }}
    @bottom-right {{
      content: "Página " counter(page) " de " counter(pages);
      font-family: sans-serif;
      font-size: 8pt;
      color: #64748B;
    }}
  }}
  body {{ font-family: sans-serif; color: #1E293B; font-size: 10pt; margin: 0; }}
  .header {{
    background: #0B192C;
    color: #F8FAFC;
    padding: 18px 22px;
    border-radius: 8px;
    border-left: 5px solid #00D4FF;
    margin-bottom: 16px;
  }}
  .header h1 {{ margin: 0 0 6px 0; font-size: 16pt; color: #FFFFFF; }}
  .header p {{ margin: 0; font-size: 9.5pt; color: #CBD5E1; }}
  .kpi-grid {{
    width: 100%;
    border-collapse: separate;
    border-spacing: 8px 0;
    margin: 0 -8px 16px -8px;
  }}
  .kpi-card {{
    background: #F1F5F9;
    border: 1px solid #CBD5E1;
    border-top: 3px solid #00D4FF;
    border-radius: 6px;
    padding: 10px 12px;
    text-align: center;
    width: 25%;
  }}
  .kpi-label {{ font-size: 7.5pt; color: #475569; text-transform: uppercase; font-weight: bold; }}
  .kpi-val {{ font-size: 12.5pt; font-weight: bold; color: #0B192C; margin-top: 4px; }}
  .kpi-sub {{ font-size: 7.5pt; color: #64748B; margin-top: 2px; }}
  h2 {{
    color: #0B192C;
    font-size: 12pt;
    border-bottom: 1.5px solid #00D4FF;
    padding-bottom: 4px;
    margin-top: 18px;
    margin-bottom: 8px;
  }}
  table.data {{ width: 100%; border-collapse: collapse; margin-top: 6px; font-size: 9pt; }}
  table.data th, table.data td {{ border: 1px solid #CBD5E1; padding: 6px 8px; text-align: left; }}
  table.data th {{ background: #0B192C; color: #F8FAFC; font-weight: bold; }}
  table.data tr:nth-child(even) {{ background: #F8FAFC; }}
  .img-box {{ text-align: center; margin: 10px 0; page-break-inside: avoid; }}
  img {{ max-width: 94%; max-height: 310px; border: 1px solid #CBD5E1; border-radius: 4px; padding: 4px; background: #FFF; }}
  code {{ background: #E2E8F0; padding: 1px 4px; border-radius: 3px; font-size: 8.5pt; }}
  .hash code {{ font-size: 7pt; word-break: break-all; background: transparent; padding: 0; }}
  .warn {{ background: #FFF7E0; border: 1px solid #F5B301; border-left: 5px solid #F5B301; border-radius: 6px; padding: 8px 12px; margin-bottom: 14px; font-size: 9pt; color: #5B4300; }}
</style>
</head>
<body>
  <div class="header">
    <h1>NeuroChip SNN ({ver_esc}) — Relatório Técnico de Aprovação e Hardware</h1>
    <p><strong>Módulo Principal:</strong> tt_um_neurochip_snn &nbsp;|&nbsp; <strong>Arquitetura:</strong> LIF + STDP + AER &nbsp;|&nbsp; <strong>Alvo:</strong> Tiny Tapeout Sky130 (1×2)</p>
  </div>
  {stale_html}
  <table class="kpi-grid">
    <tr>
      <td class="kpi-card">
        <div class="kpi-label">Área Sky130 (1×2)</div>
        <div class="kpi-val">{br(asic['area_mm2'], 5)} mm²</div>
        <div class="kpi-sub">{br(asic['width_um'], 1)} × {br(asic['height_um'])} µm</div>
      </td>
      <td class="kpi-card">
        <div class="kpi-label">Células Físicas</div>
        <div class="kpi-val">{br_int(asic['cells_openlane'])}</div>
        <div class="kpi-sub">{br_int(asic['cells_yosys'])} lógicas Yosys</div>
      </td>
      <td class="kpi-card">
        <div class="kpi-label">Magic DRC</div>
        <div class="kpi-val">{_esc(asic['drc_violations'])} Violações</div>
        <div class="kpi-sub">WNS = {br(asic['wns_ns'], 1)} ns @ {asic['clock_mhz']:.0f} MHz{asic_tag}</div>
      </td>
      <td class="kpi-card">
        <div class="kpi-label">FPGA ECP5</div>
        <div class="kpi-val">{br(ecp['fmax_mhz'])} MHz</div>
        <div class="kpi-sub">iCE40: {br(ice['fmax_mhz'])} MHz</div>
      </td>
    </tr>
  </table>

  <h2>1. Métricas Consolidadas (ASIC e FPGA)</h2>
  <table class="data">
    <tr><th>Alvo</th><th>Recursos / Área</th><th>Frequência / Temporização</th><th>Situação</th></tr>
    <tr><td>ASIC Sky130 ({_esc(asic['tiles'])})</td><td>{br(asic['width_um'], 1)} × {br(asic['height_um'])} µm | {br_int(asic['cells_openlane'])} células</td><td>{asic['clock_mhz']:.0f} MHz (WNS = {br(asic['wns_ns'], 1)} ns, TNS = {br(asic['tns_ns'], 1)} ns)</td><td>{_esc(asic['drc_violations'])} DRC{asic_tag}</td></tr>
    <tr><td>FPGA iCE40</td><td>{_esc(ice['lut4'])} LUT4 | {_esc(ice['ffs'])} FFs | {_esc(ice['lcs'])} LCs</td><td>{_fpga_status(ice)}</td><td>{_esc(ice['errors'])} Erros</td></tr>
    <tr><td>FPGA ECP5</td><td>{_esc(ecp['lut4'])} LUT4 | {_esc(ecp['ccu2c'])} CCU2C | {_esc(ecp['ffs'])} FFs</td><td>{_fpga_status(ecp)}</td><td>{_esc(ecp['errors'])} Erros</td></tr>
  </table>

  <h2>2. Leiaute Físico GDSII (Sky130 1×2)</h2>
  {gds_html}

  <h2>3. Leiaute PCB de Bancada (Rev 1.1)</h2>
  {pcb_html}

  <h2>4. Integridade Criptográfica dos Artefatos (SHA-256)</h2>
  <table class="data">
    <tr><th>Artefato</th><th>Arquivo</th><th>SHA-256</th></tr>
    {rows}
  </table>
</body>
</html>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", default=REPORT_VERSION, help="Versão exibida no relatório (padrão: v1.0.0)")
    ap.add_argument(
        "--output",
        default="",
        help="Caminho do PDF de saída (padrão: docs/neurochip_snn_report_<version>.pdf)",
    )
    args = ap.parse_args()

    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:
        raise SystemExit(
            f"ERRO ao carregar WeasyPrint: {exc}\n"
            "Instale com `pip install weasyprint` e garanta as libs do sistema "
            "(libpango-1.0-0, libcairo2, libgdk-pixbuf-2.0-0)."
        ) from exc

    metrics_path = ROOT / "docs" / "metrics.json"
    if not metrics_path.exists():
        raise SystemExit(f"Arquivo de métricas não encontrado: {metrics_path}")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))

    html_doc = build_html(metrics, rtl_sha256(), version=args.version)
    out_pdf = Path(args.output) if args.output else ROOT / f"docs/neurochip_snn_report_{args.version}.pdf"
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=html_doc, base_url=str(ROOT)).write_pdf(str(out_pdf))
    print(f"OK: PDF executivo gerado em {out_pdf}")


if __name__ == "__main__":
    main()
