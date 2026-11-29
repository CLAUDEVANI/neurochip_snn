"""Modelo de referência STDP alinhado ao RTL (pesos iniciais 30+5n e 45-5n)."""

def simulate_stdp(steps: int = 80, neuron_idx: int = 0):
    w0 = 30 + 5 * neuron_idx
    w1 = 45 - 5 * neuron_idx
    v_mem = 0
    v_th = 60
    leak = 2
    history = []

    for t in range(steps):
        pre0 = 1 if (t % 3 == 0) else 0
        pre1 = 1 if (t % 5 == 0) else 0
        v_mem = max(0, v_mem - leak) + pre0 * w0 + pre1 * w1
        post = 1 if v_mem >= v_th else 0
        if post:
            v_mem = 0
            # LTP se pré-sináptico ativo no disparo; LTD caso contrário
            w0 = min(63, w0 + 2) if pre0 else max(1, w0 - 1)
            w1 = min(63, w1 + 2) if pre1 else max(1, w1 - 1)
        history.append({"ciclo": t, "w0": w0, "w1": w1, "v_mem": v_mem, "spike": post})
    return history

if __name__ == "__main__":
    hist = simulate_stdp(steps=40)
    for row in hist[:30]:
        print(f"t={row['ciclo']:02d} w0={row['w0']:02d} w1={row['w1']:02d} v={row['v_mem']:02d} spike={row['spike']}")
