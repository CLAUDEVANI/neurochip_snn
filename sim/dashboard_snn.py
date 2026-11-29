import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from PIL import Image
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
METRICS = json.loads((ROOT / 'docs/metrics.json').read_text(encoding='utf-8'))
sys.path.insert(0, str(ROOT))
from sim.sim_snn_stdp import simulate_stdp

PRIMARY = "#00D4FF"
ACCENT = "#00FFAA"
WARN = "#FFB000"
DANGER = "#FF4B4B"

st.set_page_config(
    page_title="NeuroChip SNN — Cockpit de Engenharia",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ==============================================================================
# CSS CUSTOMIZADO (CARDS KPI + BADGES + IDENTIDADE VISUAL)
# ==============================================================================
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.4rem; padding-bottom: 2rem; }
    .hero-box {
        background: linear-gradient(135deg, #0B192C 0%, #0E1624 100%);
        border: 1px solid rgba(0, 212, 255, 0.28);
        border-left: 4px solid #00D4FF;
        border-radius: 10px;
        padding: 18px 22px;
        margin-bottom: 18px;
    }
    .hero-title {
        font-size: 1.75rem;
        font-weight: 700;
        color: #F4F8FB;
        margin: 0 0 6px 0;
    }
    .hero-sub {
        font-size: 0.95rem;
        color: #9FB3C8;
        margin: 0 0 12px 0;
    }
    .badge-row { display: flex; flex-wrap: wrap; gap: 8px; }
    .badge {
        background: rgba(0, 212, 255, 0.10);
        border: 1px solid rgba(0, 212, 255, 0.35);
        color: #00D4FF;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        letter-spacing: 0.3px;
    }
    .badge-ok {
        background: rgba(0, 255, 170, 0.10);
        border-color: rgba(0, 255, 170, 0.38);
        color: #00FFAA;
    }
    div[data-testid="stMetric"] {
        background: #0E1624;
        border: 1px solid rgba(0, 212, 255, 0.22);
        border-radius: 10px;
        padding: 14px 16px;
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.22);
    }
    div[data-testid="stMetricLabel"] { color: #9FB3C8; font-size: 0.85rem; }
    div[data-testid="stMetricValue"] { color: #F4F8FB; font-weight: 700; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ==============================================================================
# CABEÇALHO EXECUTIVO
# ==============================================================================
st.markdown(
    """
    <div class="hero-box">
        <div class="hero-title">NeuroChip SNN — Monitor de Disparos, Síntese e Hardware</div>
        <div class="hero-sub">Núcleo Neuromórfico LIF + Plasticidade STDP + Roteamento AER (<code>tt_um_neurochip_snn</code>)</div>
        <div class="badge-row">
            <span class="badge">Sky130 1×2</span>
            <span class="badge badge-ok">0 Violações DRC</span>
            <span class="badge">50 MHz Signoff</span>
            <span class="badge badge-ok">FPGA iCE40 / ECP5 OK</span>
            <span class="badge">Cocotb PASS</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ==============================================================================
# BARRA LATERAL (PARÂMETROS AO VIVO + RESUMO DO CHIP)
# ==============================================================================
with st.sidebar:
    st.markdown("### Parâmetros de Análise")
    stdp_steps = st.slider("Ciclos de evolução STDP", min_value=30, max_value=160, value=80, step=10)
    stdp_neuron = st.selectbox("Neurônio monitorado (STDP)", options=[0, 1, 2, 3], format_func=lambda n: f"Neurônio N{n} (w0={30+5*n}, w1={45-5*n})")
    delta_thr = st.slider("Limiar Delta (UP/DOWN)", min_value=0.05, max_value=0.30, value=0.12, step=0.01)

    st.divider()
    st.markdown("### Resumo do Silício")
    st.caption("**Módulo:** `tt_um_neurochip_snn`")
    st.caption(f"**Área:** `{METRICS['asic']['width_um']} × {METRICS['asic']['height_um']} µm` ({METRICS['asic']['area_mm2']} mm²)")
    st.caption(f"**Células:** `{METRICS['asic']['cells_openlane']}` físicas / `{METRICS['asic']['cells_yosys']}` Yosys")
    st.caption(f"**Clock alvo:** `{METRICS['asic']['clock_mhz']:.0f} MHz` (WNS = {METRICS['asic']['wns_ns']} ns)")

# ==============================================================================
# UTILITÁRIOS DE SIMULAÇÃO E PLOTLY
# ==============================================================================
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
    matches = re.findall(r"(?:Ciclo|t)\s*[=:]?\s*(\d+).*?Neur[oô]nio\s*[=:]?\s*(\d+)", stdout, re.IGNORECASE)
    if not matches:
        matches = re.findall(r"Neur[oô]nio\s*(\d+)", stdout, re.IGNORECASE)
        return [(i, int(n)) for i, n in enumerate(matches)]
    return [(int(c), int(n)) for c, n in matches]

def parse_multilayer_output(stdout: str):
    rows = []
    for line in stdout.splitlines():
        m = re.search(r"(?:Ciclo|t)\s*[=:]?\s*(\d+).*?L1[^01]*([01]{4}).*?L2\s*\(sa[ií]da\)[^01]*([01]{4})", line, re.IGNORECASE)
        if m:
            rows.append((int(m.group(1)), m.group(2), m.group(3)))
    return rows

def style_fig(fig: go.Figure, title: str, height: int = 310, xaxis_title: str = "", yaxis_title: str = "") -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color="#E6F1FF")),
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(14,22,36,0.55)",
        hovermode="x unified",
        font=dict(color="#C8D6E5"),
        margin=dict(l=24, r=24, t=44, b=28),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        xaxis=dict(title=xaxis_title, gridcolor="rgba(255,255,255,0.06)", zeroline=False),
        yaxis=dict(title=yaxis_title, gridcolor="rgba(255,255,255,0.06)", zerolinecolor="rgba(255,255,255,0.12)"),
    )
    return fig

tab1, tab2, tab3, tab4 = st.tabs([
    "1. Simulação (AER + Multicamada + STDP)",
    "2. Síntese & FPGA",
    "3. Física & Signoff (Sky130)",
    "4. Bancada, BOM & Downloads",
])

# ==============================================================================
# ABA 1: SIMULAÇÃO
# ==============================================================================
with tab1:
    col_btn1, col_btn2 = st.columns(2)
    run_aer = col_btn1.button("Executar Simulação AER (Sinal Real)", type="primary", use_container_width=True)
    run_ml = col_btn2.button("Executar Simulação Multicamada (L1 → L2)", use_container_width=True)

    t_axis = np.linspace(0, 200, 200)
    signal = np.sin(2 * np.pi * t_axis / 50.0)
    signal[70:115] += 0.65 * np.sin(2 * np.pi * t_axis[70:115] / 7.0)
    delta = np.diff(signal, prepend=signal[0])
    up_idx = np.where(delta > delta_thr)[0]
    dn_idx = np.where(delta < -delta_thr)[0]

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

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total de Disparos AER", total_spikes)
    m2.metric("Neurônios Ativos", active_neurons)
    m3.metric("Taxa Média (disparos/ciclo)", f"{rate_per_cycle:.2f}")
    m4.metric("Eventos Delta (UP / DOWN)", f"{len(up_idx)} / {len(dn_idx)}")

    fig_sig = go.Figure()
    fig_sig.add_trace(go.Scatter(
        x=t_axis, y=signal, name="Tensão 60 Hz + Surto (pu)",
        line=dict(color=PRIMARY, width=2.2),
        fill="tozeroy", fillcolor="rgba(0, 212, 255, 0.08)",
    ))
    fig_sig.add_trace(go.Scatter(
        x=up_idx, y=signal[up_idx], mode="markers", name="Delta UP",
        marker=dict(color=ACCENT, symbol="triangle-up", size=8),
    ))
    fig_sig.add_trace(go.Scatter(
        x=dn_idx, y=signal[dn_idx], mode="markers", name="Delta DOWN",
        marker=dict(color=DANGER, symbol="triangle-down", size=8),
    ))
    if aer_events:
        sx, _ = zip(*aer_events)
        sx_clip = [min(x, 199) for x in sx]
        fig_sig.add_trace(go.Scatter(
            x=sx_clip, y=[0] * len(sx_clip), mode="markers", name="Disparos AER (Saída)",
            marker=dict(color=WARN, symbol="line-ns-open", size=14),
        ))
    st.plotly_chart(style_fig(fig_sig, "Sinal Elétrico, Eventos Delta (UP/DOWN) e Disparos AER", 330, "Ciclo", "Amplitude (pu)"), use_container_width=True)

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
                st.plotly_chart(style_fig(fig_ml, "Raster Multicamada (Propagação L1 → L2 — 8 Neurônios)", 290, "Ciclo", "Neurônio"), use_container_width=True)
            else:
                st.info("Log da simulação multicamada:\n```\n" + out[-1200:] + "\n```")

    df_stdp = pd.DataFrame(simulate_stdp(steps=stdp_steps, neuron_idx=stdp_neuron))
    fig_stdp = go.Figure()
    fig_stdp.add_trace(go.Scatter(x=df_stdp["ciclo"], y=df_stdp["w0"], name=f"Peso w0 (inicial {30+5*stdp_neuron})", line=dict(color=PRIMARY, width=2.5)))
    fig_stdp.add_trace(go.Scatter(x=df_stdp["ciclo"], y=df_stdp["w1"], name=f"Peso w1 (inicial {45-5*stdp_neuron})", line=dict(color=ACCENT, width=2.5)))
    st.plotly_chart(style_fig(fig_stdp, f"Evolução dos Pesos Sinápticos STDP — Neurônio N{stdp_neuron}", 280, "Ciclo", "Peso (1..63)"), use_container_width=True)

    st.markdown("#### Fluxo da Arquitetura de Hardware")
    st.graphviz_chart(
        """
        digraph {
            rankdir=LR;
            bgcolor="transparent";
            node [shape=box, style="rounded,filled", fillcolor="#0E1624", color="#00D4FF", fontcolor="#F4F8FB", fontname="Sans", fontsize=11];
            edge [color="#00FFAA", penwidth=1.5];
            A [label="Sinal 60 Hz\\n+ Surto"];
            B [label="Codificador Delta\\n(UP / DOWN)"];
            C [label="Camada SNN\\n(4× LIF + STDP)"];
            D [label="Roteador AER\\n(aer_top)"];
            E [label="Saída Digital\\nuo_out[7:0]"];
            A -> B -> C -> D -> E;
        }
        """,
        use_container_width=True,
    )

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
    st.plotly_chart(style_fig(fig_bar, "Frequência Máxima Validada por Alvo", 310, "", "MHz"), use_container_width=True)

# ==============================================================================
# ABA 3: FÍSICA & SIGNOFF (SKY130 1x2)
# ==============================================================================
with tab3:
    st.subheader("Aprovação Física (Signoff) — ASIC Sky130 (Tiny Tapeout 1×2)")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(f"Área do Tile ({METRICS['asic']['tiles']})", f"{METRICS['asic']['width_um']} × {METRICS['asic']['height_um']} µm", f"{METRICS['asic']['area_mm2']} mm²")
    c2.metric("Células Físicas (OpenLane)", f"{METRICS['asic']['cells_openlane']}", f"vs. {METRICS['asic']['cells_yosys']} lógicas Yosys")
    c3.metric("Violações Magic DRC", str(METRICS["asic"]["drc_violations"]), "Aprovado")
    c4.metric(f"Temporização @ {METRICS['asic']['clock_mhz']:.0f} MHz", f"WNS = {METRICS['asic']['wns_ns']} ns", f"TNS = {METRICS['asic']['tns_ns']} ns")

    layers_dir = ROOT / "docs" / "gds_layers"
    gds_img = ROOT / "docs" / "gds_die_layout.png"

    modo_vis = st.radio(
        "Modo de visualização do silício",
        ["Seletor de Camadas (poly, li1, met1, via1, met2, via2, met3)", "Die Completo 4K (Todas as camadas)"],
        horizontal=True,
    )

    img_to_show = None
    titulo_gds = "Leiaute Físico GDSII — Sky130 1×2 (Use o scroll ou selecione uma área para zoom)"

    if modo_vis.startswith("Seletor") and layers_dir.exists():
        camadas_sel = st.multiselect(
            "Camadas ativas (Sky130)",
            options=["poly", "li1", "met1", "via1", "met2", "via2", "met3"],
            default=["poly", "li1", "met1", "via1", "met2", "via2", "met3"],
        )
        if camadas_sel:
            comp = None
            for cam in camadas_sel:
                fp = layers_dir / f"{cam}.png"
                if fp.exists():
                    arr = np.asarray(Image.open(fp).convert("RGB"), dtype=np.uint8)
                    comp = arr if comp is None else np.maximum(comp, arr)
            if comp is not None:
                img_to_show = comp
                titulo_gds = f"Camadas ativas: {', '.join(camadas_sel)} (Zoom interativo)"
        else:
            st.info("Selecione ao menos uma camada acima para exibir o leiaute.")
    elif gds_img.exists():
        img_to_show = Image.open(gds_img)

    if img_to_show is not None:
        fig_gds = px.imshow(img_to_show)
        fig_gds.update_xaxes(showticklabels=False, showgrid=False, zeroline=False)
        fig_gds.update_yaxes(showticklabels=False, showgrid=False, zeroline=False)
        fig_gds.update_layout(
            title=titulo_gds,
            height=640,
            margin=dict(l=0, r=0, t=40, b=0),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            dragmode="zoom",
        )
        st.plotly_chart(
            fig_gds,
            use_container_width=True,
            config={"scrollZoom": True, "displayModeBar": True},
        )
    elif modo_vis.startswith("Die") and not gds_img.exists():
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
        d1.download_button("Baixar Esquema PCB (.svg)", data=svg_path.read_bytes(), file_name="esquema_eletronico_snn.svg", mime="image/svg+xml", use_container_width=True)

    pdf_path = ROOT / "docs" / "neurochip_snn_report_v1.0.0.pdf"
    if pdf_path.exists():
        d2.download_button("Exportar Relatório Técnico Assinado (.pdf)", data=pdf_path.read_bytes(), file_name="neurochip_snn_report_v1.0.0.pdf", mime="application/pdf", use_container_width=True)
