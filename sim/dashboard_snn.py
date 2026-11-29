import re
import subprocess
from pathlib import Path
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sim.sim_snn_stdp import simulate_stdp

ROOT = Path(__file__).resolve().parent.parent
PRIMARY = "#00D4FF"
ACCENT  = "#00FFAA"
WARN    = "#FFB000"
DANGER  = "#FF4B4B"

st.set_page_config(page_title="NeuroChip SNN — Monitor de Engenharia", layout="wide")
st.title("NeuroChip SNN — Monitor de Disparos, Síntese e Hardware")

def rtl_mtime_key() -> float:
    files = list((ROOT / "rtl").glob("*.v"))
    return max((f.stat().st_mtime for f in files), default=0.0)

@st.cache_data(show_spinner=False)
def run_sim_cached(cmd_arg: str, _mtime: float):
    proc = subprocess.run(
        [str(ROOT / "neurochip_snn.sh"), cmd_arg],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout, proc.stderr

def parse_aer_output(stdout: str):
    # Casa com ou sem acento (Neuronio / Neurônio)
    matches = re.findall(r"(?:Ciclo|t)\s*[=:]?\s*(\d+).*?Neur[oô]nio\s*[=:]?\s*(\d+)", stdout, re.IGNORECASE)
    if not matches:
        matches = re.findall(r"Neur[oô]nio\s*(\d+)", stdout, re.IGNORECASE)
        return [(i, int(n)) for i, n in enumerate(matches)]
    return [(int(c), int(n)) for c, n in matches]

def parse_multilayer_output(stdout: str):
    # Casa L1 e L2(saida) / L2(saída) com bits
    rows = []
    for line in stdout.splitlines():
        m = re.search(r"(?:Ciclo|t)\s*[=:]?\s*(\d+).*?L1[^01]*([01]{4}).*?L2\s*\(sa[ií]da\)[^01]*([01]{4})", line, re.IGNORECASE)
        if m:
            rows.append((int(m.group(1)), m.group(2), m.group(3)))
    return rows

tab1, tab2, tab3, tab4 = st.tabs([
    "1. Simulação (AER + Multicamada + STDP)",
    "2. Síntese & FPGA",
    "3. Física & Signoff (Sky130)",
    "4. Bancada, BOM & Downloads",
])

# ==============================================================================
# ABA 1: SIMULAÇÃO (AER + DELTA UP/DOWN + RASTER L1/L2 + EVOLUÇÃO STDP)
# ==============================================================================
with tab1:
    st.subheader("Simulação Funcional RTL (AER + Multicamada) e Plasticidade STDP")
    col_btn1, col_btn2 = st.columns(2)
    run_aer = col_btn1.button("Executar Simulação AER (Sinal Real)", type="primary")
    run_ml  = col_btn2.button("Executar Simulação Multicamada (L1 → L2)")

    # Sinal analógico 60 Hz + surto e eventos delta UP/DOWN
    t_axis = np.linspace(0, 200, 200)
    signal = np.sin(2 * np.pi * t_axis / 50.0)
    signal[70:115] += 0.65 * np.sin(2 * np.pi * t_axis[70:115] / 7.0)
    delta = np.diff(signal, prepend=signal[0])
    up_idx = np.where(delta > 0.12)[0]
    dn_idx = np.where(delta < -0.12)[0]

    aer_events = []
    if run_aer:
        with st.spinner("Executando simulação RTL (sim-real)..."):
            rc, out, err = run_sim_cached("sim-real", rtl_mtime_key())
        if rc != 0:
            st.error(f"Falha ao executar `sim-real` (código {rc}):\n```\n{err or out}\n```")
        else:
            aer_events = parse_aer_output(out)
            if not aer_events:
                st.warning("Simulação concluída, mas nenhum disparo foi capturado no log.")

    total_spikes = len(aer_events)
    active_neurons = len({n for _, n in aer_events})
    rate_per_cycle = total_spikes / 200.0

    m1, m2, m3 = st.columns(3)
    m1.metric("Total de Disparos AER", total_spikes)
    m2.metric("Neurônios Ativos", active_neurons)
    m3.metric("Taxa Média (disparos/ciclo)", f"{rate_per_cycle:.2f}")

    fig_sig = go.Figure()
    fig_sig.add_trace(go.Scatter(x=t_axis, y=signal, name="Tensão 60 Hz + Surto (pu)", line=dict(color=PRIMARY, width=2)))
    fig_sig.add_trace(go.Scatter(x=up_idx, y=signal[up_idx], mode="markers", name="Evento Delta UP", marker=dict(color=ACCENT, symbol="triangle-up", size=8)))
    fig_sig.add_trace(go.Scatter(x=dn_idx, y=signal[dn_idx], mode="markers", name="Evento Delta DOWN", marker=dict(color=DANGER, symbol="triangle-down", size=8)))
    if aer_events:
        sx, _ = zip(*aer_events)
        sx_clip = [min(x, 199) for x in sx]
        fig_sig.add_trace(go.Scatter(x=sx_clip, y=[0]*len(sx_clip), mode="markers", name="Disparos AER (Saída)", marker=dict(color=WARN, symbol="line-ns-open", size=14)))
    fig_sig.update_layout(title="Sinal Elétrico, Eventos Delta (UP/DOWN) e Disparos AER", height=320, template="plotly_dark", margin=dict(l=20, r=20, t=40, b=20))
    st.plotly_chart(fig_sig, use_container_width=True)

    # Raster Multicamada (8 neurônios: L1[0..3] + L2[0..3])
    if run_ml:
        with st.spinner("Executando simulação multicamada..."):
            rc, out, err = run_sim_cached("sim-multi", rtl_mtime_key())
        if rc != 0:
            st.error(f"Falha ao executar `sim-multi` (código {rc}):\n```\n{err or out}\n```")
        else:
            ml_rows = parse_multilayer_output(out)
            if ml_rows:
                xs, ys, colors = [], [], []
                for ciclo, l1_bits, l2_bits in ml_rows:
                    for i, b in enumerate(reversed(l1_bits)):
                        if b == "1":
                            xs.append(ciclo); ys.append(f"L1-N{i}"); colors.append(PRIMARY)
                    for i, b in enumerate(reversed(l2_bits)):
                        if b == "1":
                            xs.append(ciclo); ys.append(f"L2-N{i}"); colors.append(ACCENT)
                fig_ml = go.Figure(go.Scatter(x=xs, y=ys, mode="markers", marker=dict(color=colors, size=9, symbol="square")))
                fig_ml.update_layout(title="Raster Multicamada (Propagação L1 → L2 — 8 Neurônios)", height=300, template="plotly_dark", margin=dict(l=20, r=20, t=40, b=20))
                st.plotly_chart(fig_ml, use_container_width=True)
            else:
                st.info("Log da simulação multicamada:\n```\n" + out[-1200:] + "\n```")

    # Gráfico de Evolução dos Pesos STDP
    st.subheader("Evolução dos Pesos Sinápticos (STDP)")
    df_stdp = pd.DataFrame(simulate_stdp(steps=80, neuron_idx=0))
    fig_stdp = go.Figure()
    fig_stdp.add_trace(go.Scatter(x=df_stdp["ciclo"], y=df_stdp["w0"], name="Peso w0 (inicial 30)", line=dict(color=PRIMARY, width=2.5)))
    fig_stdp.add_trace(go.Scatter(x=df_stdp["ciclo"], y=df_stdp["w1"], name="Peso w1 (inicial 45)", line=dict(color=ACCENT, width=2.5)))
    fig_stdp.update_layout(title="Convergência STDP (LTP / LTD) — Alinhado ao RTL", xaxis_title="Ciclo", yaxis_title="Peso (6 bits: 1..63)", height=280, template="plotly_dark", margin=dict(l=20, r=20, t=40, b=20))
    st.plotly_chart(fig_stdp, use_container_width=True)

# ==============================================================================
# ABA 2: SÍNTESE & FPGA
# ==============================================================================
with tab2:
    st.subheader("Síntese Lógica (Yosys) e Place & Route em FPGA")
    df_fpga = pd.DataFrame([
        {"Alvo": "Síntese Lógica Yosys (pré-PnR)", "Recursos": "1.689 células lógicas genéricas", "Frequência": "—", "Situação": "OK"},
        {"Alvo": "FPGA iCE40 (nextpnr-ice40)", "Recursos": "572 LUT4 | 172 FFs | 759/1280 LCs (59%)", "Frequência": "96,26 MHz (Aprovado @ 12 MHz)", "Situação": "0 Erros"},
        {"Alvo": "FPGA ECP5 (nextpnr-ecp5)", "Recursos": "408 LUT4 | 164 CCU2C | 172 FFs (3%)", "Frequência": "103,42 MHz (Aprovado @ 25 MHz)", "Situação": "0 Erros"},
    ])
    st.dataframe(df_fpga, use_container_width=True, hide_index=True)

    fig_bar = go.Figure(go.Bar(
        x=["iCE40 (Alvo 12 MHz)", "ECP5 (Alvo 25 MHz)", "ASIC Sky130 (Alvo 50 MHz)"],
        y=[96.26, 103.42, 50.0],
        marker_color=[PRIMARY, ACCENT, WARN],
        text=["96,26 MHz", "103,42 MHz", "50,00 MHz"],
        textposition="auto",
    ))
    fig_bar.update_layout(title="Frequência Máxima Validada por Alvo", yaxis_title="MHz", height=300, template="plotly_dark")
    st.plotly_chart(fig_bar, use_container_width=True)

# ==============================================================================
# ABA 3: FÍSICA & SIGNOFF (SKY130 1x2)
# ==============================================================================
with tab3:
    st.subheader("Aprovação Física (Signoff) — ASIC Sky130 (Tiny Tapeout 1×2)")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Área do Tile (1×2)", "161,0 × 225,76 µm", "0,03635 mm²")
    c2.metric("Células Físicas (OpenLane)", "4.058", "vs. 1.689 lógicas Yosys")
    c3.metric("Violações Magic DRC", "0", "Aprovado")
    c4.metric("Temporização @ 50 MHz", "WNS = 0,0 ns", "TNS = 0,0 ns")

    gds_img = ROOT / "docs" / "gds_die_layout.png"
    if gds_img.exists():
        st.image(str(gds_img), caption="Leiaute Físico GDSII — Sky130 1×2 (tt_um_neurochip_snn)", use_container_width=True)
    else:
        st.warning("Arquivo `docs/gds_die_layout.png` não encontrado.")

# ==============================================================================
# ABA 4: BANCADA, BOM ÚNICA & DOWNLOADS
# ==============================================================================
with tab4:
    st.subheader("Leiaute PCB de Bancada (Rev 1.1), BOM Única (JLCPCB) e Relatórios")

    svg_path = ROOT / "docs" / "esquema_eletronico_snn.svg"
    if svg_path.exists():
        st.image(str(svg_path), caption="Esquema e Leiaute PCB Rev 1.1", use_container_width=True)

    st.markdown("### Lista de Materiais Única (`hardware/kicad/bom_jlcpcb.csv`)")
    bom_path = ROOT / "hardware" / "kicad" / "bom_jlcpcb.csv"
    if bom_path.exists():
        st.dataframe(pd.read_csv(bom_path), use_container_width=True, hide_index=True)

    st.markdown("### Downloads de Engenharia")
    d1, d2 = st.columns(2)
    if svg_path.exists():
        d1.download_button("Baixar Esquema PCB (.svg)", data=svg_path.read_bytes(), file_name="esquema_eletronico_snn.svg", mime="image/svg+xml")

    pdf_path = ROOT / "docs" / "neurochip_snn_report_v1.0.0.pdf"
    if pdf_path.exists():
        d2.download_button("Exportar Relatório Técnico Assinado (.pdf)", data=pdf_path.read_bytes(), file_name="neurochip_snn_report_v1.0.0.pdf", mime="application/pdf")
