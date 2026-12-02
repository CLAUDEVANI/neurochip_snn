import hashlib
import json
import os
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
from sim.encode_signal_aer import build_signal, encode_events, DEFAULT_THRESHOLD
from sim.rtl_hash import rtl_sha256
from sim.sim_snn_stdp import run_core
from sim.snn_model import INIT_WEIGHTS

PRIMARY = "#00D4FF"
ACCENT = "#00FFAA"
WARN = "#FFB000"
DANGER = "#FF4B4B"

# Frescura das métricas: comparam o carimbo SHA-256 do RTL (info.yaml -> source_files) com o RTL atual.
RTL_HASH = rtl_sha256()
ASIC_STALE = METRICS["asic"].get("rtl_sha256") != RTL_HASH
FPGA_STALE = METRICS["fpga"].get("rtl_sha256") != RTL_HASH
CLK_PS = 10_000        # período do clock dos testbenches (100 MHz) em ps; converte t[ps] -> ciclo
SIM_TIMEOUT_S = 300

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
    .badge-warn {
        background: rgba(255, 176, 0, 0.10);
        border-color: rgba(255, 176, 0, 0.45);
        color: #FFB000;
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
def _badge(text: str, kind: str = "") -> str:
    return f'<span class="badge {kind}">{text}</span>'


_asic, _fpga = METRICS["asic"], METRICS["fpga"]
_badges = [_badge(f"Sky130 {_asic['tiles']}")]
if ASIC_STALE:
    _badges.append(_badge(f"ASIC: signoff de {_asic.get('signoff_date', '?')} (RTL anterior)", "badge-warn"))
else:
    _badges.append(_badge("0 Violações DRC" if _asic["drc_violations"] == 0 else f"{_asic['drc_violations']} violações DRC",
                          "badge-ok" if _asic["drc_violations"] == 0 else "badge-warn"))
_badges.append(_badge(f"{_asic['clock_mhz']:.0f} MHz alvo"))
if FPGA_STALE:
    _badges.append(_badge("FPGA: métricas defasadas", "badge-warn"))
elif _fpga["ice40"]["errors"] == 0 and _fpga["ecp5"]["errors"] == 0:
    _badges.append(_badge("FPGA iCE40 / ECP5 OK", "badge-ok"))
else:
    _badges.append(_badge("FPGA: falha de timing", "badge-warn"))
badges_html = "\n            ".join(_badges)

st.markdown(
    f"""
    <div class="hero-box">
        <div class="hero-title">NeuroChip SNN — Monitor de Disparos, Síntese e Hardware</div>
        <div class="hero-sub">Núcleo Neuromórfico LIF + Plasticidade STDP + Roteamento AER (<code>tt_um_neurochip_snn</code>)</div>
        <div class="badge-row">
            {badges_html}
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
    stdp_steps = st.slider("Ciclos de evolução STDP", min_value=30, max_value=200, value=200, step=10)
    stdp_neuron = st.selectbox("Neurônio monitorado (STDP)", options=[0, 1, 2, 3], format_func=lambda n: f"Neurônio N{n} (w0={30+5*n}, w1={45-5*n})")
    delta_thr = st.slider("Limiar Delta (UP/DOWN)", min_value=0.10, max_value=0.60, value=DEFAULT_THRESHOLD, step=0.01,
                          help="Vale para o gráfico, o modelo STDP e a simulação RTL (mesmo codificador).")

    st.divider()
    st.markdown("### Resumo do Silício")
    st.caption("**Módulo:** `tt_um_neurochip_snn`")
    st.caption(f"**Área:** `{METRICS['asic']['width_um']} × {METRICS['asic']['height_um']} µm` ({METRICS['asic']['area_mm2']} mm²)")
    st.caption(f"**Células:** `{METRICS['asic']['cells_openlane']}` físicas / `{METRICS['asic']['cells_yosys']}` Yosys")
    st.caption(f"**Clock alvo:** `{METRICS['asic']['clock_mhz']:.0f} MHz` (WNS = {METRICS['asic']['wns_ns']} ns)")
    if ASIC_STALE:
        st.warning(f"Métricas ASIC do signoff de {METRICS['asic'].get('signoff_date', '?')}: o RTL mudou desde então.", icon="⚠️")

# ==============================================================================
# UTILITÁRIOS DE SIMULAÇÃO E PLOTLY
# ==============================================================================
def sources_key() -> str:
    """Impressão digital das fontes da simulação (rtl/, tb/ e codificador): muda quando qualquer uma muda."""
    h = hashlib.sha256()
    paths = sorted((ROOT / "rtl").glob("*.v")) + sorted((ROOT / "tb").glob("*.v")) + [ROOT / "sim" / "encode_signal_aer.py"]
    for f in paths:
        h.update(f.name.encode() + b"\0" + f.read_bytes())
    return h.hexdigest()

@st.cache_data(show_spinner=False)
def run_sim_cached(cmd_arg: str, src_key: str, threshold: float):
    # src_key e threshold compõem a chave de cache. Atenção: parâmetros com prefixo "_" NÃO entram
    # na chave do st.cache_data, o que serviria resultado antigo mesmo com o RTL alterado.
    env = dict(os.environ, AER_THRESHOLD=str(threshold))
    try:
        proc = subprocess.run(
            [str(ROOT / "neurochip_snn.sh"), cmd_arg],
            cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=SIM_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"Tempo limite de {SIM_TIMEOUT_S}s excedido."
    except OSError as exc:
        return 127, "", str(exc)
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
            cyc = int(m.group(1))
            if not line.lstrip().lower().startswith("ciclo"):
                cyc //= CLK_PS   # o testbench imprime t em ps; converte para índice de ciclo
            rows.append((cyc, m.group(2), m.group(3)))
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

def br(x: float, nd: int = 2) -> str:
    return f"{x:.{nd}f}".replace(".", ",")

def br_int(n: int) -> str:
    return f"{n:,}".replace(",", ".")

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
    run_aer = col_btn1.button("Executar Simulação AER (Sinal Real)", type="primary", width="stretch")
    run_ml = col_btn2.button("Executar Simulação Multicamada (L1 → L2)", width="stretch")

    # Sinal e eventos delta vêm do MESMO codificador usado na simulação RTL (sim/encode_signal_aer.py)
    signal = np.array(build_signal(200))
    t_axis = np.arange(len(signal))
    events, n_up, n_dn = encode_events(list(signal), float(delta_thr))
    up_idx = np.array([i for i, e in enumerate(events) if e == 2], dtype=int)
    dn_idx = np.array([i for i, e in enumerate(events) if e == 3], dtype=int)

    if run_aer:
        with st.spinner("Executando simulação RTL (sim-real)..."):
            rc, out, err = run_sim_cached("sim-real", sources_key(), float(delta_thr))
        if rc != 0:
            st.session_state["aer_run"] = {"error": f"Falha ao executar `sim-real` (código {rc}):\n```\n{err or out}\n```"}
        else:
            st.session_state["aer_run"] = {"events": parse_aer_output(out), "thr": float(delta_thr)}

    # Resultados ficam em session_state: não somem quando outro widget (slider etc.) dispara um rerun.
    aer_run = st.session_state.get("aer_run") or {}
    aer_events = []
    if "error" in aer_run:
        st.error(aer_run["error"])
    elif "events" in aer_run:
        aer_events = aer_run["events"]
        if abs(aer_run["thr"] - float(delta_thr)) > 1e-9:
            st.info(f"A simulação RTL exibida usou limiar {aer_run['thr']:.2f}; execute novamente para usar {delta_thr:.2f}.")
        if not aer_events:
            st.warning("Simulação concluída, mas nenhum disparo foi capturado no log.")
        else:
            # Selo de equivalência: o modelo de referência recebe o mesmo estímulo (+ ciclos extras de esvaziamento da fila)
            ref_events = encode_events(build_signal(200), aer_run["thr"])[0] + [0] * 12
            ref_addrs = [r["aer_addr"] for r in run_core(ref_events) if r["aer_valid"]]
            rtl_addrs = [n for _, n in aer_events]
            if rtl_addrs == ref_addrs:
                st.success(f"RTL ≡ modelo de referência: {len(rtl_addrs)} eventos AER idênticos, na mesma ordem.")
            else:
                n_cmp = min(len(rtl_addrs), len(ref_addrs))
                first = next((i for i in range(n_cmp) if rtl_addrs[i] != ref_addrs[i]), n_cmp)
                st.warning(f"RTL e modelo de referência divergem (RTL: {len(rtl_addrs)} eventos; modelo: {len(ref_addrs)}; "
                           f"primeira diferença no evento nº {first + 1}).")

    total_spikes = len(aer_events)
    active_neurons = len({n for _, n in aer_events})
    rate_per_cycle = total_spikes / len(signal)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total de Disparos AER", total_spikes)
    m2.metric("Neurônios Ativos", active_neurons)
    m3.metric("Taxa Média (disparos/ciclo)", f"{rate_per_cycle:.2f}")
    m4.metric("Eventos Delta (UP / DOWN)", f"{n_up} / {n_dn}")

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
    st.plotly_chart(style_fig(fig_sig, "Sinal Elétrico, Eventos Delta (UP/DOWN) e Disparos AER", 330, "Ciclo", "Amplitude (pu)"), width="stretch")

    if run_ml:
        with st.spinner("Executando simulação multicamada..."):
            rc, out, err = run_sim_cached("sim-multi", sources_key(), float(delta_thr))
        if rc != 0:
            st.session_state["ml_run"] = {"error": f"Falha ao executar `sim-multi` (código {rc}):\n```\n{err or out}\n```"}
        else:
            st.session_state["ml_run"] = {"rows": parse_multilayer_output(out), "log": out[-1200:]}

    ml_run = st.session_state.get("ml_run") or {}
    if "error" in ml_run:
        st.error(ml_run["error"])
    elif "rows" in ml_run:
        if ml_run["rows"]:
            xs, ys, colors = [], [], []
            for ciclo, l1_bits, l2_bits in ml_run["rows"]:
                for i, b in enumerate(reversed(l1_bits)):
                    if b == "1":
                        xs.append(ciclo); ys.append(f"L1-N{i}"); colors.append(PRIMARY)
                for i, b in enumerate(reversed(l2_bits)):
                    if b == "1":
                        xs.append(ciclo); ys.append(f"L2-N{i}"); colors.append(ACCENT)
            fig_ml = go.Figure(go.Scatter(x=xs, y=ys, mode="markers", marker=dict(color=colors, size=9, symbol="square")))
            fig_ml.update_yaxes(categoryorder="array", categoryarray=[f"L1-N{i}" for i in range(4)] + [f"L2-N{i}" for i in range(4)])
            st.plotly_chart(style_fig(fig_ml, "Raster Multicamada (Propagação L1 → L2 — 8 Neurônios)", 330, "Ciclo", "Neurônio"), width="stretch")
        else:
            st.info("Log da simulação multicamada:\n```\n" + ml_run["log"] + "\n```")

    # Pesos STDP: modelo cycle-accurate (idêntico ao RTL, verificado no Cocotb) sobre o estímulo real
    hist = run_core(events[:stdp_steps])
    cyc = [r["ciclo"] for r in hist]
    w0_series = [r["weights"][2 * stdp_neuron] for r in hist]
    w1_series = [r["weights"][2 * stdp_neuron + 1] for r in hist]
    post_cycles = [r["ciclo"] for r in hist if r["spikes"][stdp_neuron]]
    fig_stdp = go.Figure()
    fig_stdp.add_trace(go.Scatter(x=cyc, y=w0_series, name=f"Peso w0 — entrada UP (inicial {30+5*stdp_neuron})", line=dict(color=PRIMARY, width=2.5)))
    fig_stdp.add_trace(go.Scatter(x=cyc, y=w1_series, name=f"Peso w1 — entrada DOWN (inicial {45-5*stdp_neuron})", line=dict(color=ACCENT, width=2.5)))
    fig_stdp.add_trace(go.Scatter(x=post_cycles, y=[0] * len(post_cycles), mode="markers", name="Disparo do neurônio",
                                  marker=dict(color=WARN, symbol="line-ns-open", size=14)))
    st.plotly_chart(style_fig(fig_stdp, f"Evolução dos Pesos Sinápticos STDP — Neurônio N{stdp_neuron} (modelo idêntico ao RTL)", 300, "Ciclo", "Peso (0..127)"), width="stretch")

    init_w = [w for pair in INIT_WEIGHTS for w in pair]
    final_w = hist[-1]["weights"] if hist else init_w
    with st.expander("Pesos das 8 sinapses (inicial × final)"):
        st.dataframe(pd.DataFrame({
            "Sinapse": list(range(8)),
            "Neurônio": [f"N{i // 2}" for i in range(8)],
            "Entrada": ["UP" if i % 2 == 0 else "DOWN" for i in range(8)],
            "Inicial": init_w,
            "Final": final_w,
            "Variação": [f - i for f, i in zip(final_w, init_w)],
        }), width="stretch", hide_index=True)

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
            D [label="Roteador AER\\n(round-robin)"];
            E [label="Saída Digital\\nuo_out[7:0]"];
            S [label="Sincronizador 2-FF\\n+ borda de subida"];
            F [label="Telemetria de Pesos\\nuio_out[7:0]"];
            A -> B -> S -> C -> D -> E;
            C -> F;
        }
        """,
        width="stretch",
    )

# ==============================================================================
# ABA 2: SÍNTESE & FPGA
# ==============================================================================
with tab2:
    st.subheader("Síntese Lógica (Yosys) e Place & Route em FPGA")
    ice, ecp = METRICS["fpga"]["ice40"], METRICS["fpga"]["ecp5"]
    if FPGA_STALE:
        st.warning("As métricas FPGA foram geradas com um RTL diferente do atual. Rode `./neurochip_snn.sh pnr-all` "
                   "e depois `python3 scripts/update_metrics.py`.")
    elif METRICS["fpga"].get("toolchain"):
        st.caption(f"Métricas do RTL atual (carimbo SHA-256 conferido). Ferramentas: {METRICS['fpga']['toolchain']}.")
    df_fpga = pd.DataFrame([
        {"Alvo": "Síntese Lógica Yosys (pré-PnR, ASIC)",
         "Recursos": f"{br_int(METRICS['asic']['cells_yosys'])} células lógicas genéricas",
         "Frequência": "—",
         "Situação": f"RTL do signoff de {METRICS['asic'].get('signoff_date', '?')}" if ASIC_STALE else "OK"},
        {"Alvo": "FPGA iCE40 (nextpnr-ice40)",
         "Recursos": f"{ice['lut4']} LUT4 | {ice['ffs']} FFs | {ice['lcs']} LCs",
         "Frequência": f"{br(ice['fmax_mhz'])} MHz (alvo {ice['target_mhz']:.0f} MHz)",
         "Situação": f"{ice['errors']} erros"},
        {"Alvo": "FPGA ECP5 (nextpnr-ecp5)",
         "Recursos": f"{ecp['lut4']} LUT4 | {ecp['ccu2c']} CCU2C | {ecp['ffs']} FFs ({ecp['util']})",
         "Frequência": f"{br(ecp['fmax_mhz'])} MHz (alvo {ecp['target_mhz']:.0f} MHz)",
         "Situação": f"{ecp['errors']} erros"},
    ])
    st.dataframe(df_fpga, width="stretch", hide_index=True)

    bar_vals = [ice["fmax_mhz"], ecp["fmax_mhz"], METRICS["asic"]["clock_mhz"]]
    fig_bar = go.Figure(go.Bar(
        x=[f"iCE40 (alvo {ice['target_mhz']:.0f} MHz)", f"ECP5 (alvo {ecp['target_mhz']:.0f} MHz)",
           f"ASIC Sky130 (signoff @ {METRICS['asic']['clock_mhz']:.0f} MHz)"],
        y=bar_vals,
        marker=dict(color=[PRIMARY, ACCENT, WARN],
                    pattern=dict(shape=["/" if FPGA_STALE else "", "/" if FPGA_STALE else "", "/" if ASIC_STALE else ""])),
        text=[f"{br(v)} MHz" for v in bar_vals],
        textposition="auto",
    ))
    st.plotly_chart(style_fig(fig_bar, "Frequência por Alvo (hachurado = métrica de RTL anterior)", 310, "", "MHz"), width="stretch")

# ==============================================================================
# ABA 3: FÍSICA & SIGNOFF (SKY130 1x2)
# ==============================================================================
with tab3:
    st.subheader("Aprovação Física (Signoff) — ASIC Sky130 (Tiny Tapeout 1×2)")
    if ASIC_STALE:
        st.warning(
            f"Estas métricas são do signoff de {METRICS['asic'].get('signoff_date', '?')} "
            f"(commit `{METRICS['asic'].get('signoff_commit', '?')}`). O RTL mudou desde então (sincronizador 2-FF, "
            "árbitro round-robin e telemetria de pesos): reexecute o OpenLane e depois "
            "`python3 scripts/update_metrics.py --asic-signed-off`."
        )
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(f"Área do Tile ({METRICS['asic']['tiles']})", f"{METRICS['asic']['width_um']} × {METRICS['asic']['height_um']} µm", f"{METRICS['asic']['area_mm2']} mm²")
    c2.metric("Células Físicas (OpenLane)", f"{METRICS['asic']['cells_openlane']}", f"vs. {METRICS['asic']['cells_yosys']} lógicas Yosys")
    c3.metric("Violações Magic DRC", str(METRICS["asic"]["drc_violations"]), "Aprovado (RTL anterior)" if ASIC_STALE else "Aprovado")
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
            width="stretch",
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
        st.image(str(svg_path), caption="Esquema e Leiaute PCB Rev 1.1", width="stretch")

    st.markdown("### Lista de Materiais Única (`hardware/kicad/bom_jlcpcb.csv`)")
    bom_path = ROOT / "hardware" / "kicad" / "bom_jlcpcb.csv"
    if bom_path.exists():
        st.dataframe(pd.read_csv(bom_path), width="stretch", hide_index=True)

    st.markdown("### Downloads de Engenharia")
    d1, d2 = st.columns(2)
    if svg_path.exists():
        d1.download_button("Baixar Esquema PCB (.svg)", data=svg_path.read_bytes(), file_name="esquema_eletronico_snn.svg", mime="image/svg+xml", width="stretch")

    pdf_path = ROOT / "docs" / "neurochip_snn_report_v1.0.0.pdf"
    if pdf_path.exists():
        d2.download_button("Exportar Relatório Técnico Assinado (.pdf)", data=pdf_path.read_bytes(), file_name="neurochip_snn_report_v1.0.0.pdf", mime="application/pdf", width="stretch")
