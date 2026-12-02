## Como funciona

O **NeuroChip SNN** implementa um núcleo neuromórfico digital em Verilog sintetizável composto por:
- **Neurônios LIF** (`lif_neuron.v`) de 8 bits com vazamento por deslocamento (`LEAK_SHIFT = 3`) e limiar configurável (`V_TH = 100`).
- **Sinapses STDP** (`stdp_synapse.v`) com plasticidade local (LTP/LTD) e saturação segura em `MAX_W = 127`.
- **Roteamento AER** (`aer_top.v`) para entrada e saída serializada de eventos de disparo, com árbitro *round-robin* (sem inanição de neurônios).
- **Entradas protegidas** (`tt_um_neurochip_snn.v`): sincronizador de 2 flip-flops em `ui_in[2:0]` e detector de borda de subida em `ui_in[1]`, de modo que um botão/chave segurado gera **um único** evento AER.
- **Telemetria em hardware** (`tt_um_neurochip_snn.v`) expondo um contador de 4 bits (`uo_out[6:3]`) e o sinal de status `core_en` (`uo_out[7]`).
- **Telemetria de pesos STDP**: `ui_in[5:3]` seleciona uma das 8 sinapses e o peso de 8 bits correspondente sai em `uio_out[7:0]` (`uio_oe = 0xFF`). Valores iniciais: `30, 45, 35, 40, 40, 35, 45, 30`.

## Como testar

1. Aplique reset (`rst_n = 0` por alguns ciclos, depois `rst_n = 1`) e habilite o chip (`ena = 1`, `ui_in[0] = 1`).
2. Envie pulsos AER em `ui_in[1]` (cada **subida** de `0 → 1` é um evento; mantenha o canal em `ui_in[2]`, `0` ou `1`, estável antes de subir `ui_in[1]`). Segurar `ui_in[1]` em `1` **não** gera eventos adicionais. Latência de entrada: 2 ciclos de clock.
3. Monitore `uo_out[0]` (`aer_out_valid`), o endereço do neurônio em `uo_out[2:1]` e o incremento do contador de telemetria em `uo_out[6:3]`.
4. Para acompanhar o aprendizado, escolha a sinapse em `ui_in[5:3]` (0 a 7) e leia o peso em `uio_out[7:0]`; ele muda (LTP +3 / LTD −2, faixa 0 a 127) conforme os eventos chegam.
