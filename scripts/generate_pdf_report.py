import hashlib
import json
from pathlib import Path
from weasyprint import HTML

ROOT = Path(__file__).resolve().parent.parent
METRICS = json.loads((ROOT / 'docs/metrics.json').read_text(encoding='utf-8'))

def sha256_file(path: Path) -> str:
    if not path.exists():
        return "arquivo-não-encontrado"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

artifacts = [
    ("Leiaute GDSII (PNG)", ROOT / "docs/gds_die_layout.png"),
    ("Esquema PCB Rev 1.1 (SVG)", ROOT / "docs/esquema_eletronico_snn.svg"),
    ("Bitstream FPGA iCE40", ROOT / "build/neurochip_ice40.bin"),
    ("Bitstream FPGA ECP5", ROOT / "build/neurochip_ecp5.bit"),
    ("Pacote Tiny Tapeout 1×2", ROOT / "build/tt_submission_1x2.tar.gz"),
    ("GDSII Sky130", ROOT / "build/gds_artifacts/neurochip-snn-gdsii/tt_um_neurochip_snn.gds"),
]

rows = "\n".join(
    f"<tr><td>{name}</td><td><code>{p.name}</code></td><td class='hash'><code>{sha256_file(p)}</code></td></tr>"
    for name, p in artifacts
)

html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<style>
  @page {{
    size: A4;
    margin: 18mm 14mm 18mm 14mm;
    @bottom-left {{
      content: "NeuroChip SNN (v1.0.0) — Relatório Técnico de Aprovação e Hardware";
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
</style>
</head>
<body>
  <div class="header">
    <h1>NeuroChip SNN (v1.0.0) — Relatório Técnico de Aprovação e Hardware</h1>
    <p><strong>Módulo Principal:</strong> tt_um_neurochip_snn &nbsp;|&nbsp; <strong>Arquitetura:</strong> LIF + STDP + AER &nbsp;|&nbsp; <strong>Alvo:</strong> Tiny Tapeout Sky130 (1×2)</p>
  </div>

  <table class="kpi-grid">
    <tr>
      <td class="kpi-card">
        <div class="kpi-label">Área Sky130 (1×2)</div>
        <div class="kpi-val">0,03635 mm²</div>
        <div class="kpi-sub">161,0 × 225,76 µm</div>
      </td>
      <td class="kpi-card">
        <div class="kpi-label">Células Físicas</div>
        <div class="kpi-val">4.058</div>
        <div class="kpi-sub">1.689 lógicas Yosys</div>
      </td>
      <td class="kpi-card">
        <div class="kpi-label">Magic DRC</div>
        <div class="kpi-val">0 Violações</div>
        <div class="kpi-sub">WNS = 0,0 ns @ 50 MHz</div>
      </td>
      <td class="kpi-card">
        <div class="kpi-label">FPGA ECP5</div>
        <div class="kpi-val">103,42 MHz</div>
        <div class="kpi-sub">iCE40: 96,26 MHz</div>
      </td>
    </tr>
  </table>

  <h2>1. Métricas Consolidadas (ASIC e FPGA)</h2>
  <table class="data">
    <tr><th>Alvo</th><th>Recursos / Área</th><th>Frequência / Temporização</th><th>Situação</th></tr>
    <tr><td>ASIC Sky130 (1×2)</td><td>161,0 × 225,76 µm | 4.058 células</td><td>50 MHz (WNS = 0,0 ns, TNS = 0,0 ns)</td><td>0 DRC</td></tr>
    <tr><td>FPGA iCE40</td><td>572 LUT4 | 172 FFs | 759/1280 LCs</td><td>96,26 MHz (Aprovado a 12 MHz)</td><td>0 Erros</td></tr>
    <tr><td>FPGA ECP5</td><td>408 LUT4 | 164 CCU2C | 172 FFs</td><td>103,42 MHz (Aprovado a 25 MHz)</td><td>0 Erros</td></tr>
  </table>

  <h2>2. Leiaute Físico GDSII (Sky130 1×2)</h2>
  <div class="img-box"><img src="file://{(ROOT / 'docs/gds_die_layout.png').as_posix()}"></div>

  <h2>3. Leiaute PCB de Bancada (Rev 1.1)</h2>
  <div class="img-box"><img src="file://{(ROOT / 'docs/esquema_eletronico_snn.svg').as_posix()}"></div>

  <h2>4. Integridade Criptográfica dos Artefatos (SHA-256)</h2>
  <table class="data">
    <tr><th>Artefato</th><th>Arquivo</th><th>SHA-256</th></tr>
    {rows}
  </table>
</body>
</html>
"""

out_pdf = ROOT / "docs/neurochip_snn_report_v1.0.0.pdf"
HTML(string=html, base_url=str(ROOT)).write_pdf(str(out_pdf))
print(f"OK: PDF executivo gerado em {out_pdf}")
