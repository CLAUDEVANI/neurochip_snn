"""Modelo de referência (golden model) cycle-accurate do NeuroChip SNN.

Espelha o RTL linha a linha:
  - rtl/lif_neuron.v         -> LIF 8 bits, vazamento v>>3, limiar 100, reset a zero no disparo
  - rtl/stdp_synapse.v       -> traços de 4 bits (janela 5), LTP=+3, LTD=-2, peso 0..127
  - rtl/snn_layer.v          -> 4 neurônios x 2 sinapses, soma saturada em 8 bits
  - rtl/aer_top.v            -> fila de 1 bit por neurônio + árbitro round-robin
  - rtl/tt_um_neurochip_snn.v-> sincronizador 2-FF, borda de subida em valid, contador de disparos

Cada chamada a ``step`` equivale a UMA borda de subida do clock. As saídas retornadas
são as observadas logo APÓS a borda (estado estável antes da próxima).
"""

WIDTH = 8
V_TH = 100
LEAK_SHIFT = 3
MAX_W = 127
WINDOW = 5
LTP = 3
LTD = 2
N_NEURONS = 4
N_SYN = 8

INIT_WEIGHTS: tuple[tuple[int, int], ...] = tuple(
    (30 + 5 * n, 45 - 5 * n) for n in range(N_NEURONS)
)


class CoreModel:
    """Equivalente a ``aer_top`` (que contém ``snn_layer``)."""

    def __init__(self) -> None:
        self.v: list[int] = []
        self.spk: list[int] = []
        self.w: list[int] = []
        self.pre_tr: list[int] = []
        self.post_tr: list[int] = []
        self.pending: list[int] = []
        self.rr_ptr: int = 0
        self.reset()

    def reset(self) -> None:
        self.v = [0] * N_NEURONS            # v_mem de cada neurônio
        self.spk = [0] * N_NEURONS          # spike_out registrado
        self.w = [w for pair in INIT_WEIGHTS for w in pair]  # w[2n], w[2n+1]
        self.pre_tr = [0] * N_SYN
        self.post_tr = [0] * N_SYN
        self.pending = [0] * N_NEURONS
        self.rr_ptr = 0

    # --- árbitro round-robin (combinacional sobre pending/rr_ptr) -------------
    def _arbitrate(self) -> tuple[bool, int]:
        for k in range(N_NEURONS):
            idx = (self.rr_ptr + k) % N_NEURONS
            if self.pending[idx]:
                return True, idx
        return False, 0

    @property
    def aer_out(self) -> tuple[bool, int]:
        """(valid, addr) combinacional a partir do estado atual."""
        return self._arbitrate()

    def weight(self, sel: int) -> int:
        return self.w[sel & 7]

    def step(self, en: int | bool, aer_valid: int | bool, aer_addr: int | bool) -> tuple[bool, int]:
        """Aplica uma borda de subida. Retorna (aer_out_valid, aer_out_addr) pós-borda."""
        spikes_in = [int(aer_valid and not aer_addr), int(aer_valid and aer_addr)]
        out_valid, out_addr = self._arbitrate()

        if en:
            old_spk = list(self.spk)
            new_v: list[int] = []
            new_spk: list[int] = []
            for n in range(N_NEURONS):
                syn_sum = 0
                for k in (0, 1):
                    if spikes_in[k]:
                        syn_sum += self.w[2 * n + k]
                syn_sum = min(syn_sum, 255)               # soma saturada em 8 bits
                leak = self.v[n] >> LEAK_SHIFT
                v_next = (self.v[n] - leak) + syn_sum     # 9 bits (sem overflow)
                if v_next >= V_TH:
                    new_spk.append(1)
                    new_v.append(0)
                else:
                    new_spk.append(0)
                    new_v.append(v_next & 0xFF)

            # sinapses: usam traços ANTIGOS, pre_spike atual e post_spike registrado
            for s in range(N_SYN):
                n, k = divmod(s, 2)
                pre, post = spikes_in[k], old_spk[n]
                pre_tr, post_tr, w = self.pre_tr[s], self.post_tr[s], self.w[s]

                self.pre_tr[s] = WINDOW if pre else max(pre_tr - 1, 0)
                self.post_tr[s] = WINDOW if post else max(post_tr - 1, 0)

                if post and pre_tr > 0:                   # LTP (prioridade)
                    self.w[s] = MAX_W if w + LTP > MAX_W else w + LTP
                elif pre and post_tr > 0:                 # LTD
                    self.w[s] = 0 if w < LTD else w - LTD

            # fila AER: usa spikes_out ANTIGO e a máscara do evento atendido
            served = [0] * N_NEURONS
            if out_valid:
                served[out_addr] = 1
            self.pending = [
                (self.pending[n] & (1 - served[n])) | old_spk[n] for n in range(N_NEURONS)
            ]
            if out_valid:
                self.rr_ptr = (out_addr + 1) % N_NEURONS

            self.v, self.spk = new_v, new_spk
        else:
            self.spk = [0] * N_NEURONS                    # lif_neuron zera spike_out com en=0

        return self._arbitrate()


class ChipModel:
    """Equivalente a ``tt_um_neurochip_snn`` (pinos ui_in/uo_out/uio_out)."""

    def __init__(self) -> None:
        self.core = CoreModel()
        self.en_sync: list[int] = []
        self.valid_sync: list[int] = []
        self.addr_sync: list[int] = []
        self.spike_cnt: int = 0
        self.reset()

    def reset(self) -> None:
        self.core.reset()
        self.en_sync = [0, 0]
        self.valid_sync = [0, 0, 0]
        self.addr_sync = [0, 0]
        self.spike_cnt = 0

    def step(self, ui_in: int, ena: int = 1) -> tuple[int, int]:
        """Uma borda de subida com ``ui_in`` estável. Retorna (uo_out, uio_out) pós-borda."""
        core_en = int(ena and self.en_sync[1])
        valid_pulse = self.valid_sync[1] & (1 - self.valid_sync[2])
        addr = self.addr_sync[1]

        out_valid_before, _ = self.core.aer_out
        if core_en and out_valid_before:
            self.spike_cnt = (self.spike_cnt + 1) & 0xF

        self.core.step(core_en, valid_pulse, addr)

        self.en_sync = [ui_in & 1, self.en_sync[0]]
        self.valid_sync = [(ui_in >> 1) & 1, self.valid_sync[0], self.valid_sync[1]]
        self.addr_sync = [(ui_in >> 2) & 1, self.addr_sync[0]]

        return self.outputs(ui_in, ena)

    def outputs(self, ui_in: int, ena: int = 1) -> tuple[int, int]:
        core_en = int(ena and self.en_sync[1])
        out_valid, out_addr = self.core.aer_out
        uo_out = (core_en << 7) | (self.spike_cnt << 3) | (out_addr << 1) | int(out_valid)
        uio_out = self.core.weight((ui_in >> 3) & 7)
        return uo_out, uio_out