.PHONY: py pytest sim wave sim_top wave_top real_sim sim_multi synth synth_tt synth_multi schematic pnr_all ci dashboard clean

PYTHON     ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
RTL_SRCS    = rtl/lif_neuron.v rtl/stdp_synapse.v rtl/snn_layer.v rtl/aer_top.v

py:
	./neurochip_snn.sh py

pytest:
	./neurochip_snn.sh pytest

sim:
	mkdir -p build
	iverilog -o build/sim_lif rtl/lif_neuron.v tb/tb_lif_neuron.v
	vvp build/sim_lif

wave: sim
	gtkwave build/lif_neuron.vcd &

sim_top:
	./neurochip_snn.sh sim-top

wave_top: sim_top
	gtkwave build/aer_top.vcd &

real_sim:
	./neurochip_snn.sh sim-real

sim_multi:
	./neurochip_snn.sh sim-multi

synth:
	mkdir -p build
	yosys -p "read_verilog $(RTL_SRCS); synth -top aer_top; stat"

synth_tt:
	./neurochip_snn.sh synth-tt

synth_multi:
	./neurochip_snn.sh synth-multi

schematic:
	mkdir -p build
	yosys -p "read_verilog rtl/lif_neuron.v; proc; opt; show -format svg -prefix build/lif_neuron_schematic lif_neuron"
	yosys -p "read_verilog $(RTL_SRCS); proc; opt; show -format svg -prefix build/aer_top_schematic aer_top"

pnr_all:
	./neurochip_snn.sh pnr-all

ci:
	./neurochip_snn.sh ci

dashboard:
	./neurochip_snn.sh dashboard

clean:
	./neurochip_snn.sh clean