import hashlib
import html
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sim.encode_signal_aer import DEFAULT_THRESHOLD, build_signal, encode_events
from sim.rtl_hash import rtl_sha256
from sim.sim_snn_stdp import run_core
from sim.snn_model import INIT_WEIGHTS, MAX_W, N_NEURONS, N_SYN

PRIMARY = "#00D4FF"
ACCENT = "#00FFAA"
WARN = "#FFB000"
DANGER = "#FF4B4B"

N_SAMPLES = 200
CLK_PS = 10_000        # período do clock dos testbenches (100 MHz) em ps; converte t[ps] -> ciclo
SIM_TIMEOUT_S = 300
GDS_LAYERS = ("poly", "li1", "met1", "via1", "met2", "via2", "met3")

CSS_CUSTOM = """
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
"""


# ==============================================================================
# UTILITÁRIOS PUROS E CACHE DE DADOS
# ==============================================================================
def _badge(text: str, kind: str = "") -> str:
    safe_text = html.escape(text)
    safe_kind = html.escape(kind, quote=True)
    return f'<span class="badge {safe_kind}">{safe_text}</span>'


def _mtime(path: Path) -> int:
    return path.stat().st_mtime_ns if path.exists() else 0


@st.cache_data(ttl=10, show_spinner=False)
def get_rtl_hash() -> str:
    return rtl_sha256()


@st.cache_data(show_spinner=False)
def load_metrics(metrics_path: str, mtime_ns: int) -> dict:
    return json.loads(Path(metrics_path).read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False)
def load_bom(bom_path: str, mtime_ns: int) -> pd.DataFrame:
    return pd.read_csv(bom_path)


@st.cache_data(show_spinner=False)
def load_file_bytes(file_path: str, mtime_ns: int) -> bytes:
    return Path(file_path).read_bytes()


@st.cache_data(max_entries=12, show_spinner=False)
def compose_gds_layers(layers_dir: str, camadas: tuple[str, ...], mtimes: tuple[int, ...]) -> np.ndarray | None:
    comp = None
    base = Path(layers_dir)
    for cam in camadas:
        fp = base / f"{cam}.png"
        if fp.exists():
            with Image.open(fp) as img:
                arr = np.asarray(img.convert("RGB"), dtype=np.uint8)
            comp = arr if comp is None else np.maximum(comp, arr)
    return comp


@st.cache_data(max_entries=4, show_spinner=False)
def load_gds_die(gds_path: str, mtime_ns: int) -> np.ndarray:
    with Image.open(gds_path) as img:
        return np.asarray(img.convert("RGB"), dtype=np.uint8)


def sources_key() -> str:
    """Impressão digital das fontes da simulação (rtl/, tb/ e codificador): muda quando qualquer uma muda."""
    h = hashlib.sha256()
    paths = sorted((ROOT / "rtl").glob("*.v")) + sorted((ROOT / "tb").glob("*.v")) + [ROOT / "sim" / "encode_signal_aer.py"]
    for f in paths:
        h.update(f.name.encode() + b"\0" + f.read_bytes())
    return h.hexdigest()


@st.cache_data(max_entries=16, show_spinner=False)
def run_sim_cached(cmd_arg: str, src_key: str, threshold: float) -> tuple[int, str, str]:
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


def parse_aer_output(stdout: str) -> list[tuple[int, int]]:
    matches = re.findall(r"(?:Ciclo|t)\s*[=:]?\s*(\d+).*?Neur[oô]nio\s*[=:]?\s*(\d+)", stdout, re.IGNORECASE)
    if not matches:
        matches = re.findall(r"Neur[oô]nio\s*(\d+)", stdout, re.IGNORECASE)
        return [(i, int(n)) for i, n in enumerate(matches)]
    return [(int(c), int(n)) for c, n in matches]


def parse_multilayer_output(stdout: str) -> list[tuple[int, str, str]]:
    rows: list[tuple[int, str, str]] = []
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


# ==============================================================================
# APLICAÇÃO PRINCIPAL
# ==============================================================================
def main() -> None:
    st.set_page_config(
        page_title="NeuroChip SNN — Cockpit de Engenharia",
        page_icon="🧠",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.markdown('<meta name="google" content="notranslate">', unsafe_allow_html=True)
    st.markdown(CSS_CUSTOM, unsafe_allow_html=True)

    metrics_path = ROOT / "docs" / "metrics.json"
    try:
        metrics = load_metrics(str(metrics_path), _mtime(metrics_path))
        asic = metrics["asic"]
        fpga = metrics["fpga"]
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        st.error(f"Erro ao carregar `{metrics_path.relative_to(ROOT)}`: {exc}")
        st.stop()

    rtl_hash = get_rtl_hash()
    asic_stale = asic.get("rtl_sha256") != rtl_hash
    fpga_stale = fpga.get("rtl_sha256") != rtl_hash

    # --- Cabeçalho executivo --------------------------------------------------
    badges = [_badge(f"Sky130 {asic['tiles']}")]
    if asic_stale:
        badges.append(_badge(f"ASIC: signoff de {asic.get('signoff_date', '?')} (RTL anterior)", "badge-warn"))
    else:
        badges.append(_badge(
            "0 Violações DRC" if asic["drc_violations"] == 0 else f"{asic['drc_violations']} violações DRC",
            "badge-ok" if asic["drc_violations"] == 0 else "badge-warn",
        ))
    badges.append(_badge(f"{asic['clock_mhz']:.0f} MHz alvo"))
    if fpga_stale:
        badges.append(_badge("FPGA: métricas defasadas", "badge-warn"))
    elif fpga["ice40"]["errors"] == 0 and fpga["ecp5"]["errors"] == 0:
        badges.append(_badge("FPGA iCE40 / ECP5 OK", "badge-ok"))
    else:
        badges.append(_badge("FPGA: falha de timing", "badge-warn"))

    badges_html = "\n            ".join(badges)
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

    # --- Barra lateral --------------------------------------------------------
    with st.sidebar:
        st.markdown("### Parâmetros de Análise")
        stdp_steps = st.slider("Ciclos de evolução STDP", min_value=30, max_value=N_SAMPLES, value=N_SAMPLES, step=10)
        stdp_neuron = st.selectbox(
            "Neurônio monitorado (STDP)",
            options=list(range(N_NEURONS)),
            format_func=lambda n: f"Neurônio N{n} (w0={INIT_WEIGHTS[n][0]}, w1={INIT_WEIGHTS[n][1]})",
        )
        delta_thr = st.slider(
            "Limiar Delta (UP/DOWN)",
            min_value=0.10,
            max_value=0.60,
            value=DEFAULT_THRESHOLD,
            step=0.01,
            help="Vale para o gráfico, o modelo STDP e a simulação RTL (mesmo codificador).",
        )

        st.divider()
        st.markdown("### Resumo do Silício")
        st.caption("**Módulo:** `tt_um_neurochip_snn`")
        st.caption(f"**Área:** `{asic['width_um']} × {asic['height_um']} µm` ({asic['area_mm2']} mm²)")
        st.caption(f"**Células:** `{asic['cells_openlane']}` físicas / `{asic['cells_yosys']}` Yosys")
        st.caption(f"**Clock alvo:** `{asic['clock_mhz']:.0f} MHz` (WNS = {asic['wns_ns']} ns)")
        if asic_stale:
            st.warning(f"Métricas ASIC do signoff de {asic.get('signoff_date', '?')}: o RTL mudou desde então.", icon="⚠️")

    tab1, tab2, tab3, tab4 = st.tabs([
        "1. Simulação (AER + Multicamada + STDP)",
        "2. Síntese & FPGA",
        "3. Física & Signoff (Sky130)",
        "4. Bancada, BOM & Downloads",
    ])

    # ==========================================================================
    # ABA 1: SIMULAÇÃO
    # ==========================================================================
    with tab1:
        col_btn1, col_btn2 = st.columns(2)
        run_aer = col_btn1.button("Executar Simulação AER (Sinal Real)", type="primary", width="stretch")
        run_ml = col_btn2.button("Executar Simulação Multicamada (L1 → L2)", width="stretch")

        signal = np.array(build_signal(N_SAMPLES))
        t_axis = np.arange(len(signal))
        events, n_up, n_dn = encode_events(list(signal), float(delta_thr))
        up_idx = np.array([i for i, e in enumerate(events) if e == 2], dtype=int)
        dn_idx = np.array([i for i, e in enumerate(events) if e == 3], dtype=int)
        cur_src_key = sources_key() if (run_aer or run_ml or "aer_run" in st.session_state or "ml_run" in st.session_state) else ""

        if run_aer:
            with st.spinner("Executando simulação RTL (sim-real)..."):
                rc, out, err = run_sim_cached("sim-real", cur_src_key, float(delta_thr))
            if rc != 0:
                st.session_state["aer_run"] = {"error": f"Falha ao executar `sim-real` (código {rc}):\n```\n{err or out}\n```"}
            else:
                st.session_state["aer_run"] = {"events": parse_aer_output(out), "thr": float(delta_thr), "src_key": cur_src_key}

        aer_run = st.session_state.get("aer_run") or {}
        aer_events: list[tuple[int, int]] = []
        if "error" in aer_run:
            st.error(aer_run["error"])
        elif "events" in aer_run:
            aer_events = aer_run["events"]
            if abs(aer_run["thr"] - float(delta_thr)) > 1e-9 or aer_run.get("src_key") != cur_src_key:
                st.info(f"A simulação RTL exibida usou limiar {aer_run['thr']:.2f} (ou RTL anterior); execute novamente para atualizar.")
            if not aer_events:
                st.warning("Simulação concluída, mas nenhum disparo foi capturado no log.")
            else:
                ref_events = encode_events(build_signal(N_SAMPLES), aer_run["thr"])[0] + [0] * 12
                ref_addrs = [r["aer_addr"] for r in run_core(ref_events) if r["aer_valid"]]
                rtl_addrs = [n for _, n in aer_events]
                if rtl_addrs == ref_addrs:
                    st.success(f"RTL ≡ modelo de referência: {len(rtl_addrs)} eventos AER idênticos, na mesma ordem.")
                else:
                    n_cmp = min(len(rtl_addrs), len(ref_addrs))
                    first = next((i for i in range(n_cmp) if rtl_addrs[i] != ref_addrs[i]), n_cmp)
                    st.warning(
                        f"RTL e modelo de referência divergem (RTL: {len(rtl_addrs)} eventos; modelo: {len(ref_addrs)}; "
                        f"primeira diferença no evento nº {first + 1})."
                    )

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
            sx_clip = [min(x, N_SAMPLES - 1) for x in sx]
            fig_sig.add_trace(go.Scatter(
                x=sx_clip, y=[0] * len(sx_clip), mode="markers", name="Disparos AER (Saída)",
                marker=dict(color=WARN, symbol="line-ns-open", size=14),
            ))
        st.plotly_chart(style_fig(fig_sig, "Sinal Elétrico, Eventos Delta (UP/DOWN) e Disparos AER", 330, "Ciclo", "Amplitude (pu)"), width="stretch")

        if run_ml:
            with st.spinner("Executando simulação multicamada..."):
                rc, out, err = run_sim_cached("sim-multi", cur_src_key, float(delta_thr))
            if rc != 0:
                st.session_state["ml_run"] = {"error": f"Falha ao executar `sim-multi` (código {rc}):\n```\n{err or out}\n```"}
            else:
                st.session_state["ml_run"] = {
                    "rows": parse_multilayer_output(out),
                    "log": out[-1200:],
                    "thr": float(delta_thr),
                    "src_key": cur_src_key,
                }

        ml_run = st.session_state.get("ml_run") or {}
        if "error" in ml_run:
            st.error(ml_run["error"])
        elif "rows" in ml_run:
            if abs(ml_run.get("thr", float(delta_thr)) - float(delta_thr)) > 1e-9 or ml_run.get("src_key") != cur_src_key:
                st.info(f"A simulação multicamada exibida usou limiar {ml_run['thr']:.2f} (ou RTL anterior); execute novamente para atualizar.")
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
                fig_ml.update_yaxes(
                    categoryorder="array",
                    categoryarray=[f"L1-N{i}" for i in range(N_NEURONS)] + [f"L2-N{i}" for i in range(N_NEURONS)],
                )
                st.plotly_chart(style_fig(fig_ml, f"Raster Multicamada (Propagação L1 → L2 — {N_NEURONS * 2} Neurônios)", 330, "Ciclo", "Neurônio"), width="stretch")
            else:
                st.info("Log da simulação multicamada:\n```\n" + ml_run["log"] + "\n```")

        hist = run_core(events[:stdp_steps])
        cyc = [r["ciclo"] for r in hist]
        w0_init, w1_init = INIT_WEIGHTS[stdp_neuron]
        w0_series = [r["weights"][2 * stdp_neuron] for r in hist]
        w1_series = [r["weights"][2 * stdp_neuron + 1] for r in hist]
        post_cycles = [r["ciclo"] for r in hist if r["spikes"][stdp_neuron]]

        fig_stdp = go.Figure()
        fig_stdp.add_trace(go.Scatter(x=cyc, y=w0_series, name=f"Peso w0 — entrada UP (inicial {w0_init})", line=dict(color=PRIMARY, width=2.5)))
        fig_stdp.add_trace(go.Scatter(x=cyc, y=w1_series, name=f"Peso w1 — entrada DOWN (inicial {w1_init})", line=dict(color=ACCENT, width=2.5)))
        fig_stdp.add_trace(go.Scatter(
            x=post_cycles, y=[0] * len(post_cycles), mode="markers", name="Disparo do neurônio",
            marker=dict(color=WARN, symbol="line-ns-open", size=14),
        ))
        st.plotly_chart(
            style_fig(fig_stdp, f"Evolução dos Pesos Sinápticos STDP — Neurônio N{stdp_neuron} (modelo idêntico ao RTL)", 300, "Ciclo", f"Peso (0..{MAX_W})"),
            width="stretch",
        )

        init_w = [w for pair in INIT_WEIGHTS for w in pair]
        final_w = hist[-1]["weights"] if hist else init_w
        with st.expander(f"Pesos das {N_SYN} sinapses (inicial × final)"):
            st.dataframe(pd.DataFrame({
                "Sinapse": list(range(N_SYN)),
                "Neurônio": [f"N{i // 2}" for i in range(N_SYN)],
                "Entrada": ["UP" if i % 2 == 0 else "DOWN" for i in range(N_SYN)],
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

    # ==========================================================================
    # ABA 2: SÍNTESE & FPGA
    # ==========================================================================
    with tab2:
        st.subheader("Síntese Lógica (Yosys) e Place & Route em FPGA")
        ice, ecp = fpga["ice40"], fpga["ecp5"]
        if fpga_stale:
            st.warning(
                "As métricas FPGA foram geradas com um RTL diferente do atual. Rode `./neurochip_snn.sh pnr-all` "
                "e depois `python3 scripts/update_metrics.py`."
            )
        elif fpga.get("toolchain"):
            st.caption(f"Métricas do RTL atual (carimbo SHA-256 conferido). Ferramentas: {fpga['toolchain']}.")
        df_fpga = pd.DataFrame([
            {
                "Alvo": "Síntese Lógica Yosys (pré-PnR, ASIC)",
                "Recursos": f"{br_int(asic['cells_yosys'])} células lógicas genéricas",
                "Frequência": "—",
                "Situação": f"RTL do signoff de {asic.get('signoff_date', '?')}" if asic_stale else "OK",
            },
            {
                "Alvo": "FPGA iCE40 (nextpnr-ice40)",
                "Recursos": f"{ice['lut4']} LUT4 | {ice['ffs']} FFs | {ice['lcs']} LCs",
                "Frequência": f"{br(ice['fmax_mhz'])} MHz (alvo {ice['target_mhz']:.0f} MHz)",
                "Situação": f"{ice['errors']} erros",
            },
            {
                "Alvo": "FPGA ECP5 (nextpnr-ecp5)",
                "Recursos": f"{ecp['lut4']} LUT4 | {ecp['ccu2c']} CCU2C | {ecp['ffs']} FFs ({ecp['util']})",
                "Frequência": f"{br(ecp['fmax_mhz'])} MHz (alvo {ecp['target_mhz']:.0f} MHz)",
                "Situação": f"{ecp['errors']} erros",
            },
        ])
        st.dataframe(df_fpga, width="stretch", hide_index=True)

        bar_vals = [ice["fmax_mhz"], ecp["fmax_mhz"], asic["clock_mhz"]]
        fig_bar = go.Figure(go.Bar(
            x=[
                f"iCE40 (alvo {ice['target_mhz']:.0f} MHz)",
                f"ECP5 (alvo {ecp['target_mhz']:.0f} MHz)",
                f"ASIC Sky130 (signoff @ {asic['clock_mhz']:.0f} MHz)",
            ],
            y=bar_vals,
            marker=dict(
                color=[PRIMARY, ACCENT, WARN],
                pattern=dict(shape=["/" if fpga_stale else "", "/" if fpga_stale else "", "/" if asic_stale else ""]),
            ),
            text=[f"{br(v)} MHz" for v in bar_vals],
            textposition="auto",
        ))
        st.plotly_chart(style_fig(fig_bar, "Frequência por Alvo (hachurado = métrica de RTL anterior)", 310, "", "MHz"), width="stretch")

    # ==========================================================================
    # ABA 3: FÍSICA & SIGNOFF (SKY130 1x2)
    # ==========================================================================
    with tab3:
        st.subheader("Aprovação Física (Signoff) — ASIC Sky130 (Tiny Tapeout 1×2)")
        if asic_stale:
            st.warning(
                f"Estas métricas são do signoff de {asic.get('signoff_date', '?')} "
                f"(commit `{asic.get('signoff_commit', '?')}`). O RTL mudou desde então (sincronizador 2-FF, "
                "árbitro round-robin e telemetria de pesos): reexecute o OpenLane e depois "
                "`python3 scripts/update_metrics.py --asic-signed-off`."
            )
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(f"Área do Tile ({asic['tiles']})", f"{asic['width_um']} × {asic['height_um']} µm", f"{asic['area_mm2']} mm²")
        c2.metric("Células Físicas (OpenLane)", f"{asic['cells_openlane']}", f"vs. {asic['cells_yosys']} lógicas Yosys")
        c3.metric("Violações Magic DRC", str(asic["drc_violations"]), "Aprovado (RTL anterior)" if asic_stale else "Aprovado")
        c4.metric(f"Temporização @ {asic['clock_mhz']:.0f} MHz", f"WNS = {asic['wns_ns']} ns", f"TNS = {asic['tns_ns']} ns")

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
                options=list(GDS_LAYERS),
                default=list(GDS_LAYERS),
            )
            if camadas_sel:
                camadas_t = tuple(camadas_sel)
                mtimes_t = tuple(_mtime(layers_dir / f"{cam}.png") for cam in camadas_t)
                comp = compose_gds_layers(str(layers_dir), camadas_t, mtimes_t)
                if comp is not None:
                    img_to_show = comp
                    titulo_gds = f"Camadas ativas: {', '.join(camadas_sel)} (Zoom interativo)"
            else:
                st.info("Selecione ao menos uma camada acima para exibir o leiaute.")
        elif gds_img.exists():
            img_to_show = load_gds_die(str(gds_img), _mtime(gds_img))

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

    # ==========================================================================
    # ABA 4: BANCADA, BOM ÚNICA & DOWNLOADS
    # ==========================================================================
    with tab4:
        st.subheader("Leiaute PCB de Bancada (Rev 1.1), BOM Única (JLCPCB) e Relatórios")

        svg_path = ROOT / "docs" / "esquema_eletronico_snn.svg"
        if svg_path.exists():
            st.image(str(svg_path), caption="Esquema e Leiaute PCB Rev 1.1", width="stretch")

        st.markdown("### Lista de Materiais Única (`hardware/kicad/bom_jlcpcb.csv`)")
        bom_path = ROOT / "hardware" / "kicad" / "bom_jlcpcb.csv"
        if bom_path.exists():
            st.dataframe(load_bom(str(bom_path), _mtime(bom_path)), width="stretch", hide_index=True)

        st.markdown("### Downloads de Engenharia")
        d1, d2 = st.columns(2)
        if svg_path.exists():
            d1.download_button(
                "Baixar Esquema PCB (.svg)",
                data=load_file_bytes(str(svg_path), _mtime(svg_path)),
                file_name="esquema_eletronico_snn.svg",
                mime="image/svg+xml",
                width="stretch",
            )

        pdf_path = ROOT / "docs" / "neurochip_snn_report_v1.0.0.pdf"
        if pdf_path.exists():
            d2.download_button(
                "Exportar Relatório Técnico Assinado (.pdf)",
                data=load_file_bytes(str(pdf_path), _mtime(pdf_path)),
                file_name="neurochip_snn_report_v1.0.0.pdf",
                mime="application/pdf",
                width="stretch",
            )


if __name__ == "__main__":
    main()