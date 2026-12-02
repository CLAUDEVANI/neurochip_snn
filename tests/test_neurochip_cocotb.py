import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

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

async def reset_dut_clean(dut):
    """Reset determinístico: solta rst_n em uma borda de descida (sem race com o clock)."""
    dut.ena.value = 1
    dut.rst_n.value = 0
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


@cocotb.test()
async def test_golden_model_consistency(dut):
    """Compara o RTL com o modelo de referência (sim/snn_model.py), pino a pino e ciclo a ciclo.

    Estímulo pseudo-aleatório com valid segurado, en/ena alternando e seletor de peso variando;
    qualquer divergência em uo_out ou uio_out (pesos STDP) em qualquer ciclo reprova o teste.
    """
    import random
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from sim.snn_model import ChipModel

    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut_clean(dut)

    rng = random.Random(1234)
    model = ChipModel()
    model.reset()

    en, ena, addr, hold = 1, 1, 0, 0
    spikes = 0
    ciclos = 3000
    for i in range(ciclos):
        if rng.random() < 0.02:
            en ^= 1
        if rng.random() < 0.003:
            ena ^= 1
        if hold:
            hold -= 1
            valid = 1
        else:
            valid = 1 if rng.random() < 0.45 else 0
            if rng.random() < 0.03:
                hold = rng.randint(3, 40)
        if rng.random() < 0.25:
            addr = rng.randint(0, 1)
        ui = en | (valid << 1) | (addr << 2) | (rng.randint(0, 7) << 3) | (rng.randint(0, 3) << 6)

        dut.ui_in.value = ui
        dut.ena.value = ena
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)

        uo, uio = int(dut.uo_out.value), int(dut.uio_out.value)
        m_uo, m_uio = model.step(ui, ena)
        assert (uo, uio) == (m_uo, m_uio), (
            f"Divergência no ciclo {i}: RTL uo_out=0x{uo:02x} uio_out=0x{uio:02x} | "
            f"modelo uo_out=0x{m_uo:02x} uio_out=0x{m_uio:02x}"
        )
        spikes += uo & 1

    assert spikes > 20, f"Estímulo pouco expressivo: apenas {spikes} spikes AER"
    dut._log.info(f"PASS [golden_model]: RTL == modelo em {ciclos} ciclos ({spikes} spikes AER)")


@cocotb.test()
async def test_held_valid_single_event(dut):
    """ui_in[1] segurado em 1 (botão pressionado) deve gerar UM evento AER, não um por ciclo."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut_clean(dut)

    dut.ui_in.value = 0b0000_0011  # en=1, valid=1 (permanece em 1)
    spikes = 0
    for _ in range(200):
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        spikes += int(dut.uo_out.value) & 1
    assert spikes == 0, f"valid segurado gerou {spikes} spikes (esperado 0: 1 evento isolado não dispara)"
    dut._log.info("PASS [held_valid]: valid segurado = 1 evento, 0 spikes")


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
