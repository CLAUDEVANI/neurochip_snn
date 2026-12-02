import subprocess
import sys
from pathlib import Path

from sim.encode_signal_aer import build_signal, encode_events, generate_aer_stimuli
from sim.sim_snn_stdp import default_events, run_core, simulate_stdp
from sim.snn_model import MAX_W, ChipModel, CoreModel

ROOT = Path(__file__).resolve().parent.parent
INITIAL_WEIGHTS = [30, 45, 35, 40, 40, 35, 45, 30]  # documentado no README / info.md


def test_initial_weights_match_rtl_and_docs():
    assert CoreModel().w == INITIAL_WEIGHTS


def test_stdp_model_bounds_and_learning():
    hist = run_core(default_events())
    assert len(hist) == 200
    assert any(any(r["spikes"]) for r in hist), "Modelo deve gerar disparos com o sinal de referência"
    for r in hist:
        assert all(0 <= w <= MAX_W for w in r["weights"])
    assert hist[-1]["weights"] != INITIAL_WEIGHTS, "Pesos STDP deveriam evoluir com o estímulo"


def test_simulate_stdp_api_and_ranges():
    hist = simulate_stdp(steps=80, neuron_idx=0)
    assert len(hist) == 80
    assert {"ciclo", "w0", "w1", "v_mem", "spike"} <= set(hist[0])
    assert sum(r["spike"] for r in hist) > 0, "Neurônio 0 deve disparar nos primeiros 80 ciclos"
    for r in hist:
        assert 0 <= r["w0"] <= MAX_W and 0 <= r["w1"] <= MAX_W


def test_round_robin_does_not_starve_any_neuron():
    core = CoreModel()
    served = []
    for _ in range(8):
        core.pending = [1, 1, 1, 1]  # todos pendentes a cada ciclo (carga máxima)
        valid, addr = core.aer_out
        assert valid
        served.append(addr)
        core.step(1, 0, 0)
    assert set(served) == {0, 1, 2, 3}, f"Atendimento sem rodízio: {served}"
    assert served[:4] == [0, 1, 2, 3]


def test_round_robin_serves_neuron3_even_if_neuron0_keeps_firing():
    core = CoreModel()
    served = set()
    for _ in range(8):
        core.pending[0] = 1   # neurônio 0 sempre pendente
        core.pending[3] = 1   # prioridade fixa deixaria o 3 sem atendimento
        valid, addr = core.aer_out
        served.add(addr)
        core.step(1, 0, 0)
    assert 3 in served


def test_held_valid_is_a_single_event():
    chip = ChipModel()
    chip.reset()
    for _ in range(100):
        chip.step(0b0000_0011)  # en=1, valid=1 segurado
    assert chip.spike_cnt == 0
    assert chip.core.w == INITIAL_WEIGHTS  # 1 evento isolado não dispara nem altera pesos


def test_encoder_functions_match_hex_file(tmp_path):
    out = tmp_path / "aer.hex"
    generate_aer_stimuli(filename=str(out), threshold=0.35)
    events, up, down = encode_events(build_signal(200), 0.35)
    assert [int(x, 16) for x in out.read_text().split()] == events
    assert up > 0 and down > 0


def test_encoder_threshold_changes_event_count():
    low, _, _ = encode_events(build_signal(200), 0.2)
    high, _, _ = encode_events(build_signal(200), 0.5)
    assert sum(1 for e in low if e) > sum(1 for e in high if e)


def test_sim_stdp_cli_output():
    res = subprocess.run([sys.executable, str(ROOT / "sim/sim_snn_stdp.py")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "w0=" in res.stdout and "spike=" in res.stdout
