"""Simulação STDP baseada no modelo de referência cycle-accurate do RTL (sim/snn_model.py).

Usa o MESMO estímulo da simulação Verilog (sim/encode_signal_aer.py), portanto os pesos
exibidos aqui são os que o chip realmente calcula (limiar 100, vazamento v>>3, pesos 0..127).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sim.encode_signal_aer import DEFAULT_THRESHOLD, build_signal, encode_events  # noqa: E402
from sim.snn_model import CoreModel  # noqa: E402


def default_events(num_samples: int = 200, threshold: float = DEFAULT_THRESHOLD):
    """Eventos AER (0/2/3) do sinal de referência, idênticos ao arquivo .hex da simulação RTL."""
    events, _, _ = encode_events(build_signal(num_samples), threshold)
    return events


def run_core(events, steps=None):
    """Executa o núcleo (aer_top) sobre ``events`` e devolve o estado após cada borda de clock."""
    core = CoreModel()
    history = []
    total = len(events) if steps is None else min(steps, len(events))
    for t in range(total):
        ev = events[t]
        out_valid, out_addr = core.step(1, (ev >> 1) & 1, ev & 1)
        history.append({
            "ciclo": t,
            "weights": list(core.w),
            "spikes": list(core.spk),
            "v_mem": list(core.v),
            "aer_valid": int(out_valid),
            "aer_addr": out_addr,
        })
    return history


def simulate_stdp(steps: int = 80, neuron_idx: int = 0, threshold: float = DEFAULT_THRESHOLD):
    """Evolução dos 2 pesos (w0, w1) e do disparo de um neurônio, ciclo a ciclo."""
    hist = run_core(default_events(max(steps, 200), threshold), steps)
    n = neuron_idx
    return [
        {
            "ciclo": r["ciclo"],
            "w0": r["weights"][2 * n],
            "w1": r["weights"][2 * n + 1],
            "v_mem": r["v_mem"][n],
            "spike": r["spikes"][n],
        }
        for r in hist
    ]


if __name__ == "__main__":
    hist = simulate_stdp(steps=40)
    for row in hist[:30]:
        print(f"t={row['ciclo']:02d} w0={row['w0']:02d} w1={row['w1']:02d} v={row['v_mem']:02d} spike={row['spike']}")
