`timescale 1ns / 1ps

module aer_top (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    // Entrada AER
    input  wire       aer_in_valid,
    input  wire       aer_in_addr,
    // Saída AER com fila de eventos pendentes
    output reg        aer_out_valid,
    output reg  [1:0] aer_out_addr,
    // Telemetria de pesos STDP
    input  wire [2:0] weight_sel,
    output wire [7:0] weight_out
);

    wire [1:0] spikes_in;
    wire [3:0] spikes_out;

    reg  [3:0] pending_spikes;
    reg  [3:0] served_mask;
    reg  [1:0] rr_ptr; // Ponteiro Round-Robin (próximo neurônio prioritário)

    // Decodificador AER de entrada
    assign spikes_in[0] = aer_in_valid & (~aer_in_addr);
    assign spikes_in[1] = aer_in_valid & ( aer_in_addr);

    // Camada neuromórfica (4 neurônios, 8 sinapses STDP)
    snn_layer #(
        .WIDTH(8),
        .V_TH(100)
    ) u_layer (
        .clk(clk),
        .rst_n(rst_n),
        .en(en),
        .spikes_in(spikes_in),
        .spikes_out(spikes_out),
        .weight_sel(weight_sel),
        .weight_out(weight_out)
    );

    // Árbitro Round-Robin: seleciona 1 evento pendente por ciclo a partir de rr_ptr
    always @(*) begin
        served_mask   = 4'b0000;
        aer_out_valid = 1'b0;
        aer_out_addr  = 2'd0;

        case (rr_ptr)
            2'd0: begin
                if (pending_spikes[0])      begin aer_out_valid = 1'b1; aer_out_addr = 2'd0; served_mask = 4'b0001; end
                else if (pending_spikes[1]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd1; served_mask = 4'b0010; end
                else if (pending_spikes[2]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd2; served_mask = 4'b0100; end
                else if (pending_spikes[3]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd3; served_mask = 4'b1000; end
            end
            2'd1: begin
                if (pending_spikes[1])      begin aer_out_valid = 1'b1; aer_out_addr = 2'd1; served_mask = 4'b0010; end
                else if (pending_spikes[2]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd2; served_mask = 4'b0100; end
                else if (pending_spikes[3]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd3; served_mask = 4'b1000; end
                else if (pending_spikes[0]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd0; served_mask = 4'b0001; end
            end
            2'd2: begin
                if (pending_spikes[2])      begin aer_out_valid = 1'b1; aer_out_addr = 2'd2; served_mask = 4'b0100; end
                else if (pending_spikes[3]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd3; served_mask = 4'b1000; end
                else if (pending_spikes[0]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd0; served_mask = 4'b0001; end
                else if (pending_spikes[1]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd1; served_mask = 4'b0010; end
            end
            2'd3: begin
                if (pending_spikes[3])      begin aer_out_valid = 1'b1; aer_out_addr = 2'd3; served_mask = 4'b1000; end
                else if (pending_spikes[0]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd0; served_mask = 4'b0001; end
                else if (pending_spikes[1]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd1; served_mask = 4'b0010; end
                else if (pending_spikes[2]) begin aer_out_valid = 1'b1; aer_out_addr = 2'd2; served_mask = 4'b0100; end
            end
        endcase
    end

    // Fila de eventos + avanço do ponteiro Round-Robin
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pending_spikes <= 4'b0000;
            rr_ptr         <= 2'd0;
        end else if (en) begin
            pending_spikes <= (pending_spikes & ~served_mask) | spikes_out;
            if (aer_out_valid) begin
                rr_ptr <= aer_out_addr + 2'd1;
            end
        end
    end

endmodule
