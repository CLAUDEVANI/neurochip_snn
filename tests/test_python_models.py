import subprocess
import sys
from pathlib import Path
from sim.sim_snn_stdp import simulate_stdp

ROOT = Path(__file__).resolve().parent.parent

def test_stdp_model_convergence_and_bounds():
    hist = simulate_stdp(steps=80, neuron_idx=0)
    assert len(hist) == 80
    assert hist[0]["w0"] >= 30
    spikes = sum(r["spike"] for r in hist)
    assert spikes > 0, "Modelo STDP deve gerar disparos"
    for r in hist:
        assert 1 <= r["w0"] <= 63
        assert 1 <= r["w1"] <= 63

def test_sim_stdp_cli_output():
    res = subprocess.run([sys.executable, str(ROOT / "sim/sim_snn_stdp.py")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "w0=" in res.stdout and "spike=" in res.stdout
