`timescale 1ns / 1ps

module tb_tt_um_neurochip_snn;

    reg        clk;
    reg        rst_n;
    reg        ena;
    reg  [7:0] ui_in;
    reg  [7:0] uio_in;
    wire [7:0] uo_out;
    wire [7:0] uio_out;
    wire [7:0] uio_oe;

    tt_um_neurochip_snn u_dut (
        .ui_in(ui_in),
        .uo_out(uo_out),
        .uio_in(uio_in),
        .uio_out(uio_out),
        .uio_oe(uio_oe),
        .ena(ena),
        .clk(clk),
        .rst_n(rst_n)
    );

    initial clk = 0;
    always #10 clk = ~clk; // 50 MHz

    integer i;
    integer spikes_seen;

    // Pesos iniciais do RTL: sinapse 2n = 30+5n, sinapse 2n+1 = 45-5n
    function integer expected_w(input integer idx);
        begin
            expected_w = (idx % 2 == 0) ? (30 + 5 * (idx / 2)) : (45 - 5 * (idx / 2));
        end
    endfunction

    initial begin
        rst_n       = 0;
        ena         = 0;
        ui_in       = 8'h00;
        uio_in      = 8'h00;
        spikes_seen = 0;

        #25;
        // uio_out = telemetria de pesos STDP (sinapse 0 selecionada por padrão: peso inicial 30)
        if (uio_oe !== 8'hFF || uio_out !== 8'd30) begin
            $display("ERRO: uio_oe deve ser FF e uio_out o peso inicial 30 (obtido oe=%02h out=%0d)", uio_oe, uio_out);
            $fatal(1);
        end
        if (uo_out !== 8'h00) begin
            $display("ERRO: uo_out deveria estar zerado no reset (got %02h)", uo_out);
            $fatal(1);
        end

        // Libera reset, mas mantém ena=0 (core_en deve continuar 0)
        rst_n = 1;
        ui_in = 8'b0000_0011; // en=1, aer_in_valid=1, addr=0
        @(posedge clk); #1;
        if (uo_out[7] !== 1'b0) begin
            $display("ERRO: core_en deveria ser 0 quando ena=0");
            $fatal(1);
        end

        // Telemetria: os 8 pesos iniciais devem sair em uio_out conforme ui_in[5:3]
        for (i = 0; i < 8; i = i + 1) begin
            @(negedge clk);
            ui_in = {2'b00, i[2:0], 3'b001}; // weight_sel=i, en=1
            #1;
            if (uio_out !== expected_w(i)) begin
                $display("ERRO: peso inicial da sinapse %0d: esperado %0d, obtido %0d", i, expected_w(i), uio_out);
                $fatal(1);
            end
        end

        // Habilita o chip (ena=1) e envia pulsos AER (1 ciclo ligado, 1 desligado:
        // cada subida de valid = 1 evento), trocando de canal a cada 2 pulsos
        ena = 1;
        for (i = 0; i < 120; i = i + 1) begin
            @(negedge clk);
            ui_in = {5'b00000, i[1], ~i[0], 1'b1}; // addr=i[1], valid=~i[0], en=1
            #1;
            if (uo_out[0] === 1'b1) begin
                spikes_seen = spikes_seen + 1;
            end
            @(posedge clk); #1;
            if (uo_out[7] !== 1'b1) begin
                $display("ERRO: core_en deveria ser 1 quando ena=1 e ui_in[0]=1");
                $fatal(1);
            end
        end

        if (spikes_seen == 0) begin
            $display("ERRO: Nenhum spike AER observado na saida do Tiny Tapeout!");
            $fatal(1);
        end

        // Confirma telemetria (spike_cnt modulo 16)
        if (uo_out[6:3] !== spikes_seen[3:0]) begin
            $display("ERRO: spike_cnt (%0d) diverge de spikes_seen mod 16 (%0d)",
                     uo_out[6:3], spikes_seen[3:0]);
            $fatal(1);
        end

        // ---------------------------------------------------------------
        // Regressão: valid segurado em 1 (botão pressionado) deve gerar UM
        // único evento AER, e não um por ciclo de clock.
        // ---------------------------------------------------------------
        @(negedge clk); ui_in = 8'b0000_0001; rst_n = 0;      // reset + valid=0
        repeat (3) @(negedge clk);
        rst_n = 1;
        repeat (4) @(negedge clk);
        spikes_seen = 0;
        ui_in = 8'b0000_0011;                                   // en=1, valid=1 (fica em 1)
        for (i = 0; i < 200; i = i + 1) begin
            @(negedge clk);
            #1;
            if (uo_out[0] === 1'b1) spikes_seen = spikes_seen + 1;
        end
        if (spikes_seen != 0) begin
            $display("ERRO: valid segurado em 1 gerou %0d spikes (esperado 0: 1 evento isolado nao dispara)",
                     spikes_seen);
            $fatal(1);
        end

        $display("PASS: Wrapper Tiny Tapeout validado! (pesos em uio_out, pulsos AER, valid segurado = 1 evento)");
        $finish;
    end

endmodule
