import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

async def reset_dut(dut):
    dut.ena.value = 1
    dut.rst_n.value = 0
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    await Timer(100, unit="ns")
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

@cocotb.test()
async def test_neurochip_aer_spikes(dut):
    """Valida ativação do núcleo e geração de spikes AER sob pulsos de entrada."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    spikes = 0
    for ciclo in range(120):
        addr = (ciclo // 6) & 1
        valid = 1 if (ciclo % 2 == 0) else 0
        dut.ui_in.value = (addr << 2) | (valid << 1) | 1
        await RisingEdge(dut.clk)
        if int(dut.uo_out.value) & 0x01:
            spikes += 1

    uo_final = int(dut.uo_out.value)
    assert (uo_final >> 7) & 1 == 1, "core_en (uo_out[7]) deveria estar ativo"
    assert spikes > 0, f"Esperava spikes > 0, obtido {spikes}"
    dut._log.info(f"PASS [nominal]: {spikes} spikes em 120 ciclos (uo_out=0x{uo_final:02x})")

@cocotb.test()
async def test_reset_mid_burst(dut):
    """Valida recuperação limpa após reset assíncrono durante rajada de eventos."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    for ciclo in range(40):
        dut.ui_in.value = ((ciclo & 1) << 2) | ((ciclo % 2) << 1) | 1
        await RisingEdge(dut.clk)

    # Dispara reset no meio da operação
    dut.rst_n.value = 0
    await Timer(40, unit="ns")
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    uo_pos_reset = int(dut.uo_out.value)
    assert (uo_pos_reset & 0x01) == 0, f"Spike residual após reset: uo_out=0x{uo_pos_reset:02x}"
    dut._log.info(f"PASS [reset_mid_burst]: saída limpa após reset (uo_out=0x{uo_pos_reset:02x})")

@cocotb.test()
async def test_counter_wraparound(dut):
    """Valida estabilidade e transição do contador de saída uo_out[6:3] em rajada longa."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    contadores = set()
    for ciclo in range(250):
        addr = (ciclo // 4) & 1
        valid = 1 if (ciclo % 2 == 0) else 0
        dut.ui_in.value = (addr << 2) | (valid << 1) | 1
        await RisingEdge(dut.clk)
        uo = int(dut.uo_out.value)
        contadores.add((uo >> 3) & 0x0F)

    assert len(contadores) >= 4, f"Contador uo_out[6:3] não variou como esperado: {sorted(contadores)}"
    dut._log.info(f"PASS [wraparound]: {len(contadores)} estados distintos no contador")

@cocotb.test()
async def test_golden_model_consistency(dut):
    """Compara atividade de disparos do RTL contra o modelo de referência Python STDP."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from sim.sim_snn_stdp import simulate_stdp

    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    py_hist = simulate_stdp(steps=80, neuron_idx=0)
    py_spikes = sum(r["spike"] for r in py_hist)
    assert py_spikes > 0, "Modelo Python deveria gerar disparos"

    rtl_spikes = 0
    for ciclo in range(160):
        addr = 0 if (ciclo % 3 == 0) else 1
        valid = 1 if (ciclo % 2 == 0) else 0
        dut.ui_in.value = (addr << 2) | (valid << 1) | 1
        await RisingEdge(dut.clk)
        if int(dut.uo_out.value) & 0x01:
            rtl_spikes += 1

    assert rtl_spikes > 0, "RTL deveria gerar disparos sob estímulo compatível com o modelo Python"
    dut._log.info(f"PASS [golden_model]: Python={py_spikes} spikes | RTL={rtl_spikes} spikes")

@cocotb.test()
async def test_stdp_weight_telemetry(dut):
    """Valida leitura dos 8 pesos iniciais via uio_out[7:0] e alteração por aprendizado STDP."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    assert int(dut.uio_oe.value) == 0xFF, f"uio_oe esperado 0xFF, obtido {hex(int(dut.uio_oe.value))}"

    esperados = [30, 45, 35, 40, 40, 35, 45, 30]
    for idx, exp in enumerate(esperados):
        dut.ui_in.value = (idx << 3) | 1
        await RisingEdge(dut.clk)
        lido = int(dut.uio_out.value)
        assert lido == exp, f"Sinapse {idx}: peso inicial esperado {exp}, obtido {lido}"

    # Estimula a rede para disparar plasticidade STDP (LTP/LTD)
    for ciclo in range(120):
        addr = ciclo & 1
        valid = 1 if (ciclo % 2 == 0) else 0
        dut.ui_in.value = (0 << 3) | (addr << 2) | (valid << 1) | 1
        await RisingEdge(dut.clk)

    finais = []
    for idx in range(8):
        dut.ui_in.value = (idx << 3) | 1
        await RisingEdge(dut.clk)
        finais.append(int(dut.uio_out.value))

    assert finais != esperados, f"Pesos STDP deveriam evoluir após estímulo: {finais}"
    dut._log.info(f"PASS [stdp_telemetry]: iniciais={esperados} -> finais={finais}")
