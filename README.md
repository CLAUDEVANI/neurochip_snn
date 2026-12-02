# NeuroChip SNN — Núcleo Neuromórfico (LIF + STDP + AER)

Implementação completa em Verilog RTL de um processador neuromórfico baseado em **Spiking Neural Network (SNN)** com 4 neurônios **LIF (*Leaky Integrate-and-Fire*)**, 8 sinapses com plasticidade **STDP (*Spike-Timing-Dependent Plasticity*)**, roteamento **AER (*Address-Event Representation*)**, proteção contra metaestabilidade (**sincronizador 2-FF**), **árbitro *round-robin***, telemetria de pesos em tempo real, fluxo completo de **ASIC Sky130 (Tiny Tapeout `1×2`)**, **FPGA PnR (`iCE40` e `ECP5`)**, **leiaute PCB de bancada** e **dashboard interativo em Streamlit**.

- **Módulo Top-Level:** `tt_um_neurochip_snn`
- **Repositório Principal:** `CLAUDEVANI/neurochip_snn`
- **Repositório Oficial Tiny Tapeout:** `CLAUDEVANI/ttsky-neurochip-snn`

---

## 1. Resumo Técnico e Aprovação (Signoff)

As métricas consolidadas são centralizadas em `docs/metrics.json` e consumidas dinamicamente pelo dashboard Streamlit e pelo gerador de relatório executivo em PDF (`docs/neurochip_snn_report_v1.0.0.pdf`).

| Frente | Alvo / Ferramenta | Resultado Consolidado |
| :--- | :--- | :--- |
| **ASIC (Sky130 / OpenLane)** | Tiny Tapeout `1×2` (`tt_um_neurochip_snn`) | Área `161,0 × 225,76 µm` (`0,03635 mm²`), `4.058` células físicas (`1.689` lógicas Yosys), **0 violações Magic DRC**, `WNS = 0,0 ns`, `TNS = 0,0 ns` @ **50 MHz** (`tt_um_neurochip_snn.gds` — 3,9 MB). ⚠️ **Signoff de 25/11 (RTL `d1bae50`), anterior ao sincronizador 2-FF, ao round-robin e à telemetria de pesos: reexecutar o OpenLane e rodar `python3 scripts/update_metrics.py --asic-signed-off`.** |
| **FPGA iCE40** | Yosys + nextpnr-ice40 (14 pinos fixos) | `641` LUT4, `181` FFs, `841/1280` LCs (`65%`), **`94,73 MHz`** (Aprovado a 12 MHz) → `build/neurochip_ice40.bin` |
| **FPGA ECP5** | Yosys + nextpnr-ecp5 (14 pinos fixos) | `469` LUT4, `160` CCU2C, `181` FFs (`3%`), **`95,51 MHz`** (Aprovado a 25 MHz) → `build/neurochip_ecp5.bit` |
| **Verificação RTL** | Cocotb + Icarus Verilog + pytest | **6/6 testes Cocotb aprovados** (nominal, reset *mid-burst*, *wraparound*, *golden model* cycle-accurate RTL × Python, `valid` segurado = 1 evento e telemetria STDP) |
| **Release & Submissão** | GitHub Release `v1.0.0` + `ttsky-neurochip-snn` | GDSII, bitstreams, métricas e pacote `build/tt_submission_1x2.tar.gz` sincronizados com o template oficial |

> **Sobre as métricas.** As métricas FPGA acima foram regeneradas para o RTL atual (Yosys 0.71 + nextpnr 0.11.1). A toolchain foi calibrada rodando o RTL anterior: as LCs do iCE40 reproduziram exatamente (759/1280) e a Fmax ficou a ~0,1% da reportada. O custo do sincronizador 2-FF + round-robin + telemetria de pesos foi de **+69 LUT4 (+12%) no iCE40**, e a Fmax caiu ~1,5% (iCE40) / ~7% (ECP5), ainda acima dos alvos de 12/25 MHz. Cada seção de `docs/metrics.json` carrega o SHA-256 do RTL com que foi gerada; o dashboard compara com o RTL atual e avisa quando estão defasadas.

---

## 2. Fluxograma de Utilização do Chip

```mermaid
flowchart TD
    A(["Início: Alimentação 5V -> 3,3V e Clock 50 MHz"]) --> B["Habilitar Tile: ena = 1"]
    B --> C["Reset Assíncrono: manter rst_n = 0 e liberar para rst_n = 1"]
    C --> D["Ativar Núcleo: ui_in[0] = 1"]
    D --> E{"Confirmar Status:<br/>uo_out[7] == 1?"}
    E -- "Não" --> C
    E -- "Sim" --> F["Selecionar Canal AER de Entrada:<br/>ui_in[2] = 0 ou 1"]
    F --> G["Aplicar Pulso de Estímulo:<br/>ui_in[1]: 0 -> 1 -> 0"]
    G --> H["Sincronizador 2-FF + Detector de Borda<br/>Filtra metaestabilidade e gera pulso de 1 ciclo"]
    H --> I["Processamento Neuromórfico<br/>8 Sinapses STDP LTP/LTD + 4 Neurônios LIF"]
    I --> J{"Houve Disparo<br/>de Neurônio?"}
    J -- "Não" --> F
    J -- "Sim" --> K["Árbitro Round-Robin<br/>Enfileira e atende N0..N3 sem starvation"]
    K --> L["Leitura de Eventos AER:<br/>uo_out[0] valid, uo_out[2:1] addr, uo_out[6:3] spike_cnt"]
    K --> M["Telemetria de Pesos STDP em Tempo Real:<br/>Selecionar sinapse 0..7 em ui_in[5:3]<br/>Ler peso 8 bits em uio_out[7:0]"]
    L --> F
    M --> F
```

---

## 3. Melhorias e Correções Implementadas no RTL

* **Sincronizador 2-FF + Detector de Borda (`rtl/tt_um_neurochip_snn.v`):** todas as entradas assíncronas (`ui_in[0]`, `ui_in[1]`, `ui_in[2]`) passam por registradores de sincronização de 2 estágios, e `ui_in[1]` possui detector de borda de subida de 1 ciclo para evitar disparos múltiplos por *bounce* ou pulsos longos.
* **Árbitro *Round-Robin* (`rtl/aer_top.v`):** substitui a prioridade fixa por um ponteiro rotativo (`rr_ptr`), eliminando *starvation* do neurônio 3 em rajadas simultâneas.
* **Telemetria de Pesos STDP (`rtl/snn_layer.v`, `rtl/aer_top.v`, `rtl/tt_um_neurochip_snn.v`):** multiplexador combinacional que expõe em tempo real qualquer um dos 8 pesos sinápticos (`w0` e `w1` de `N0` a `N3`, valores iniciais `[30, 45, 35, 40, 40, 35, 45, 30]`) em `uio_out[7:0]` (`uio_oe = 8'hFF`), selecionados via `ui_in[5:3]`.
* **Modelo de referência cycle-accurate (`sim/snn_model.py`):** espelha LIF, STDP, árbitro e wrapper; o Cocotb compara `uo_out` e `uio_out` do RTL com o modelo a cada ciclo (3000 ciclos pseudo-aleatórios, com `valid` segurado e `en`/`ena` alternando). O dashboard usa o mesmo modelo para plotar os pesos e exibe um selo de equivalência RTL × modelo.
* **Testbenches determinísticos:** `tb_aer_top`, `tb_aer_real_signal` e `tb_snn_multilayer` passaram a aplicar estímulos na borda de descida do clock (antes havia *race* na borda de subida); os eventos de saída são os mesmos, deslocados em 1 ciclo.

---

## 4. Leiaute Físico do Silício (GDSII — Sky130 `1×2`)

Exportado em **4K (`3840 × 3840` px)** via KLayout sem sobreposição de rótulos de texto. No dashboard Streamlit, também está disponível o **seletor interativo de 7 camadas Sky130** (`poly`, `li1`, `met1`, `via1`, `met2`, `via2`, `met3`) com zoom via Plotly.

![Leiaute Físico GDSII Sky130 1x2](docs/gds_die_layout.png)

---

## 5. Esquema Eletrônico e Leiaute PCB de Bancada

![Leiaute PCB NeuroChip SNN](docs/esquema_eletronico_snn.svg)

### Pinagem Principal (`tt_um_neurochip_snn`)

| Sinal | Direção | Função no Hardware |
| :--- | :---: | :--- |
| `clk` | Entrada | Clock principal (`50 MHz` ASIC / `12–25 MHz` FPGA) |
| `rst_n` | Entrada | Reset assíncrono ativo em nível baixo (`SW_RST` + pull-up `R1 = 10 kΩ`) |
| `ena` | Entrada | Habilitação do tile Tiny Tapeout (ligado em `+3,3 V`) |
| `ui_in[0]` | Entrada | `core_en` — habilita o núcleo SNN, sincronizado 2-FF (`S0` + pull-down `R2 = 10 kΩ`) |
| `ui_in[1]` | Entrada | `aer_in_valid` — pulso de evento AER, 2-FF + borda de subida (`S1` + pull-down `R3 = 10 kΩ`) |
| `ui_in[2]` | Entrada | `aer_in_addr` — endereço do canal de entrada, sincronizado 2-FF (`S2` + pull-down `R4 = 10 kΩ`) |
| `ui_in[5:3]` | Entrada | `weight_sel[2:0]` — seleciona qual das 8 sinapses STDP (`0` a `7`) será exibida em `uio_out` |
| `uo_out[0]` | Saída | `aer_out_valid` — detecção de disparo (`R5 = 330 Ω` → `LED0`) |
| `uo_out[2:1]` | Saída | `aer_out_addr[1:0]` — endereço do neurônio disparado (`R6..R7` → `LED1..LED2`) |
| `uo_out[6:3]` | Saída | `spike_cnt[3:0]` — contador circular de disparos de 4 bits (`R8` → `LED3..LED6`) |
| `uo_out[7]` | Saída | Situação `core_en` ativa (`R9 = 330 Ω` → `LED7`) |
| `uio_out[7:0]` | Saída | `weight_out[7:0]` — valor atual (8 bits) do peso STDP selecionado (`uio_oe = 8'hFF`) |

### Lista de Materiais (BOM — Bancada / PCB)

| Bloco | Componentes | Função |
| :--- | :--- | :--- |
| **Alimentação** | `U2` AMS1117-3.3, `C1` 10 µF, `C2` 10 µF, `C3` 100 nF, `R0` 330 Ω, `LED_PWR` | Regulação `5 V → 3,3 V`, filtragem, desacoplamento do CI e indicação de energia |
| **Clock & Reset** | `X1` Oscilador 50 MHz CMOS 3,3 V, `SW_RST`, `R1` 10 kΩ | Geração de clock e circuito de reset ativo-baixo |
| **Entradas AER** | `S0`, `S1`, `S2` (chaves/botões) + `R2`, `R3`, `R4` (10 kΩ) | Injeção manual de estímulos AER com pull-down |
| **Telemetria** | `LED0..LED7` + resistores limitadores `330 Ω` (`R5..R9`) | Visualização em tempo real de disparos, endereços e status |
| **Depuração** | `J1` Barra de pinos 2,54 mm (`CLK, RST, UI0, UO0, 3V3, GND`) | Conexão direta para analisador lógico (Saleae / PulseView) |

---

## 6. Verificação Automatizada (Cocotb 6/6 + pytest + CI)

A suíte `tests/test_neurochip_cocotb.py` valida o RTL completo em Icarus Verilog:

1. `test_neurochip_aer_spikes` — Ativação do núcleo e geração nominal de spikes AER.
2. `test_reset_mid_burst` — Recuperação limpa após reset assíncrono durante rajada de eventos.
3. `test_counter_wraparound` — Transição completa dos 16 estados do contador `uo_out[6:3]`.
4. `test_golden_model_consistency` — Compara `uo_out` e `uio_out` do RTL com o modelo cycle-accurate (`sim/snn_model.py`) em 3000 ciclos de estímulo pseudo-aleatório; qualquer divergência reprova.
5. `test_held_valid_single_event` — `ui_in[1]` segurado em 1 (botão pressionado) gera um único evento AER, não um por ciclo.
6. `test_stdp_weight_telemetry` — Validação da leitura dos 8 pesos iniciais em `uio_out[7:0]` e evolução por aprendizado STDP após estímulo.

O `pytest` cobre o modelo, o codificador, o árbitro round-robin, as ferramentas de métricas e o dashboard (via `AppTest`, sem navegador). `./neurochip_snn.sh sim-all` executa tudo, inclusive o Cocotb (`sim-cocotb`), e é o que a CI roda.

---

## 7. Dashboard Interativo (Streamlit) e Relatório PDF

O painel `sim/dashboard_snn.py` (sem avisos de obsolescência, usando `width="stretch"`) integra simulação SNN, métricas dinâmicas de `docs/metrics.json`, visualizador GDSII 4K com seletor de 7 camadas Sky130 (`docs/gds_layers/`), esquema PCB (`docs/esquema_eletronico_snn.svg`) e exportação de relatório técnico.

```bash
cd ~/neurochip_snn
source .venv/bin/activate
./neurochip_snn.sh dashboard
```

Para regenerar o relatório executivo em PDF (os números vêm de `docs/metrics.json` e o aviso de defasagem é automático; a tabela de SHA-256 usa `build/`, então gere os artefatos antes):
```bash
./neurochip_snn.sh pnr-all && python3 scripts/update_metrics.py
python3 scripts/generate_pdf_report.py   # requer weasyprint
```

---

## 8. Compilação, Testes, FPGA e Submissão Tiny Tapeout

```bash
# Ambiente virtual fixado (requirements-lock.txt)
cd ~/neurochip_snn && source .venv/bin/activate

# Bateria completa de validação (pytest, Cocotb 6/6, CI e PnR iCE40/ECP5)
pytest -v
./neurochip_snn.sh sim-cocotb
./neurochip_snn.sh ci
./neurochip_snn.sh pnr-all

# Após alterar o RTL: atualizar as métricas FPGA a partir de build/*.rpt
python3 scripts/update_metrics.py
# Após reendurecer o ASIC no OpenLane (e atualizar a seção "asic" de docs/metrics.json): carimbar o RTL do signoff
python3 scripts/update_metrics.py --asic-signed-off

# Gravação em hardware FPGA (com a placa conectada na USB)
iceprog build/neurochip_ice40.bin
openFPGALoader -b <sua_placa_ecp5> build/neurochip_ecp5.bit

# Sincronização com o repositório oficial do Tiny Tapeout
./scripts/prepare_tt_repo.sh ~/ttsky-neurochip-snn
```
