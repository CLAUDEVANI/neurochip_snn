#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

VENV_DIR="$PROJECT_DIR/.venv"
PYTHON_BIN="python3"
STREAMLIT_BIN="streamlit"
PYTEST_BIN="pytest"

if [ -d "$VENV_DIR/bin" ]; then
    PATH="$VENV_DIR/bin:$PATH"
    export PATH
fi

[ -x "$VENV_DIR/bin/python" ]    && PYTHON_BIN="$VENV_DIR/bin/python"
[ -x "$VENV_DIR/bin/streamlit" ] && STREAMLIT_BIN="$VENV_DIR/bin/streamlit"
[ -x "$VENV_DIR/bin/pytest" ]    && PYTEST_BIN="$VENV_DIR/bin/pytest"

# Listas explícitas de fontes RTL (fonte única de verdade)
RTL_SRCS=(
    rtl/lif_neuron.v
    rtl/stdp_synapse.v
    rtl/snn_layer.v
    rtl/aer_top.v
)
TT_SRCS=(
    "${RTL_SRCS[@]}"
    rtl/tt_um_neurochip_snn.v
)
MULTI_SRCS=(
    rtl/lif_neuron.v
    rtl/stdp_synapse.v
    rtl/snn_layer.v
    rtl/snn_multilayer.v
)

require_cmd() {
    local bin="$1"
    local hint="${2:-}"
    if ! command -v "$bin" >/dev/null 2>&1; then
        echo "ERRO: '$bin' não encontrado no PATH.${hint:+ $hint}" >&2
        exit 127
    fi
}

show_help() {
    cat << 'USAGE'
Uso: ./neurochip_snn.sh <comando>

Comandos disponíveis:
  py          Valida o modelo Python / simulação STDP
  pytest      Executa a suíte de testes Python (pytest)
  sim-top     Simula o chip completo (AER + STDP)
  sim-real    Codifica sinal real e roda simulação Verilog
  sim-multi   Simula a rede neural multicamada (2 camadas)
  sim-corner  Executa testbench auto-verificável de corner cases
  sim-tt      Valida o wrapper Tiny Tapeout (pinout + telemetria)
  sim-cocotb  Executa a suíte Cocotb (inclui comparação RTL x modelo de referência)
  sim-all     Executa todas as validações Python e simulações RTL
  synth-tt    Sintetiza tt_um_neurochip_snn no Yosys e salva relatório
  synth-multi Sintetiza snn_multilayer no Yosys e salva relatório
  synth-ice40 Sintetiza tt_um_neurochip_snn para FPGA Lattice iCE40
  synth-ecp5  Sintetiza tt_um_neurochip_snn para FPGA Lattice ECP5
  synth-fpga  Executa sínteses FPGA (iCE40 + ECP5)
  synth-all   Executa todas as sínteses (ASIC + FPGA) no Yosys
  pnr-ice40   Place & Route (iCE40-HX1K) + bitstream .bin
  pnr-ecp5    Place & Route (ECP5-25F) + bitstream .bit
  pnr-all     Executa Place & Route + bitstreams (iCE40 + ECP5)
  ci          Executa o pipeline completo (sim-all + synth-all)
  dashboard   Abre o painel Streamlit (usa .venv se existir)
  clean       Limpa artefatos temporários em build/
  help        Exibe esta ajuda
USAGE
}

cmd="${1:-help}"

case "$cmd" in
    py)
        "$PYTHON_BIN" sim/sim_snn_stdp.py
        ;;
    pytest)
        if command -v "$PYTEST_BIN" >/dev/null 2>&1 || [ -x "$PYTEST_BIN" ]; then
            "$PYTEST_BIN" -v tests/
        else
            "$PYTHON_BIN" -m pytest -v tests/
        fi
        ;;
    sim-top)
        require_cmd iverilog
        require_cmd vvp
        mkdir -p build
        iverilog -o build/sim_top "${RTL_SRCS[@]}" tb/tb_aer_top.v
        vvp build/sim_top
        ;;
    sim-real)
        require_cmd iverilog
        require_cmd vvp
        mkdir -p build
        "$PYTHON_BIN" sim/encode_signal_aer.py
        iverilog -o build/sim_real "${RTL_SRCS[@]}" tb/tb_aer_real_signal.v
        vvp build/sim_real
        ;;
    sim-multi)
        require_cmd iverilog
        require_cmd vvp
        mkdir -p build
        iverilog -o build/sim_multi "${MULTI_SRCS[@]}" tb/tb_snn_multilayer.v
        vvp build/sim_multi
        ;;
    sim-corner)
        require_cmd iverilog
        require_cmd vvp
        mkdir -p build
        iverilog -o build/sim_corner "${MULTI_SRCS[@]}" tb/tb_corner_cases.v
        vvp build/sim_corner
        ;;
    sim-tt)
        require_cmd iverilog
        require_cmd vvp
        mkdir -p build
        iverilog -o build/sim_tt "${TT_SRCS[@]}" tb/tb_tt_um_neurochip_snn.v
        vvp build/sim_tt
        ;;
    sim-cocotb)
        require_cmd cocotb-config "Instale com: pip install -r requirements.txt"
        require_cmd make
        rc=0
        make -f tests/Makefile.cocotb || rc=$?
        rm -rf sim_build results.xml
        exit "$rc"
        ;;
    sim-all)
        "$0" pytest
        "$0" sim-top
        "$0" sim-real
        "$0" sim-multi
        "$0" sim-corner
        "$0" sim-tt
        "$0" sim-cocotb
        ;;
    synth-tt)
        require_cmd yosys
        mkdir -p build
        yosys -p "read_verilog ${TT_SRCS[*]}; synth -top tt_um_neurochip_snn; stat" | tee build/synth_tt.rpt
        ;;
    synth-multi)
        require_cmd yosys
        mkdir -p build
        yosys -p "read_verilog ${MULTI_SRCS[*]}; synth -top snn_multilayer; stat" | tee build/synth_multi.rpt
        ;;
    synth-ice40)
        require_cmd yosys
        mkdir -p build
        yosys -p "read_verilog ${TT_SRCS[*]}; synth_ice40 -top tt_um_neurochip_snn -json build/neurochip_ice40.json; stat" | tee build/synth_ice40.rpt
        ;;
    synth-ecp5)
        require_cmd yosys
        mkdir -p build
        yosys -p "read_verilog ${TT_SRCS[*]}; synth_ecp5 -top tt_um_neurochip_snn -json build/neurochip_ecp5.json; stat" | tee build/synth_ecp5.rpt
        ;;
    synth-fpga)
        "$0" synth-ice40
        "$0" synth-ecp5
        ;;
    synth-all)
        "$0" synth-tt
        "$0" synth-multi
        "$0" synth-fpga
        ;;
    pnr-ice40)
        require_cmd nextpnr-ice40
        require_cmd icepack
        "$0" synth-ice40
        PCF_ARGS=()
        if [ -f "fpga/constraints_ice40.pcf" ]; then
            PCF_ARGS=(--pcf fpga/constraints_ice40.pcf --pcf-allow-unconstrained)
        fi
        nextpnr-ice40 --hx1k --package tq144 --json build/neurochip_ice40.json "${PCF_ARGS[@]}" --asc build/neurochip_ice40.asc 2>&1 | tee build/pnr_ice40.rpt
        icepack build/neurochip_ice40.asc build/neurochip_ice40.bin
        echo "Bitstream gerado em build/neurochip_ice40.bin"
        ;;
    pnr-ecp5)
        require_cmd nextpnr-ecp5
        require_cmd ecppack
        "$0" synth-ecp5
        LPF_ARGS=()
        if [ -f "fpga/constraints_ecp5.lpf" ]; then
            LPF_ARGS=(--lpf fpga/constraints_ecp5.lpf --lpf-allow-unconstrained)
        fi
        nextpnr-ecp5 --25k --package CABGA381 --json build/neurochip_ecp5.json "${LPF_ARGS[@]}" --textcfg build/neurochip_ecp5.config 2>&1 | tee build/pnr_ecp5.rpt
        ecppack --compress build/neurochip_ecp5.config build/neurochip_ecp5.bit
        echo "Bitstream gerado em build/neurochip_ecp5.bit"
        ;;
    pnr-all)
        "$0" pnr-ice40
        "$0" pnr-ecp5
        ;;
    ci)
        "$0" sim-all
        "$0" synth-all
        ;;
    dashboard)
        require_cmd "$STREAMLIT_BIN" "Instale com: pip install -r requirements.txt"
        "$STREAMLIT_BIN" run sim/dashboard_snn.py
        ;;
    clean)
        rm -rf build
        echo "Diretório build/ removido."
        ;;
    help|-h|--help)
        show_help
        ;;
    *)
        echo "ERRO: comando desconhecido: $cmd" >&2
        echo "" >&2
        show_help >&2
        exit 1
        ;;
esac
