`timescale 1ns / 1ps

module snn_layer #(
    parameter WIDTH = 8,
    parameter V_TH  = 100
)(
    input  wire             clk,
    input  wire             rst_n,
    input  wire             en,
    input  wire [1:0]       spikes_in,
    output wire [3:0]       spikes_out,
    input  wire [2:0]       weight_sel,
    output reg  [WIDTH-1:0] weight_out
);

    wire [WIDTH-1:0] w_flat [0:7];

    genvar n;
    generate
        for (n = 0; n < 4; n = n + 1) begin : gen_neuron
            wire [WIDTH-1:0] syn_out_0;
            wire [WIDTH-1:0] syn_out_1;
            wire [WIDTH:0]   syn_sum_ext;
            wire [WIDTH-1:0] syn_sum_sat;
            wire [WIDTH-1:0] v_mem_unused;

            // Sinapse 0 do neurônio n
            stdp_synapse #(
                .WIDTH(WIDTH),
                .INIT_W(30 + n * 5)
            ) u_syn0 (
                .clk(clk),
                .rst_n(rst_n),
                .en(en),
                .pre_spike(spikes_in[0]),
                .post_spike(spikes_out[n]),
                .weight(w_flat[2*n]),
                .syn_out(syn_out_0)
            );

            // Sinapse 1 do neurônio n
            stdp_synapse #(
                .WIDTH(WIDTH),
                .INIT_W(45 - n * 5)
            ) u_syn1 (
                .clk(clk),
                .rst_n(rst_n),
                .en(en),
                .pre_spike(spikes_in[1]),
                .post_spike(spikes_out[n]),
                .weight(w_flat[2*n + 1]),
                .syn_out(syn_out_1)
            );

            // Soma saturada em 8 bits (evita overflow)
            assign syn_sum_ext = syn_out_0 + syn_out_1;
            assign syn_sum_sat = syn_sum_ext[WIDTH] ? {WIDTH{1'b1}} : syn_sum_ext[WIDTH-1:0];

            // Neurônio LIF
            lif_neuron #(
                .WIDTH(WIDTH),
                .V_TH(V_TH),
                .LEAK_SHIFT(3)
            ) u_lif (
                .clk(clk),
                .rst_n(rst_n),
                .en(en),
                .syn_in(syn_sum_sat),
                .spike_out(spikes_out[n]),
                .v_mem(v_mem_unused)
            );
        end
    endgenerate

    // Mux combinacional para leitura dos 8 pesos STDP em tempo real
    always @(*) begin
        case (weight_sel)
            3'd0: weight_out = w_flat[0];
            3'd1: weight_out = w_flat[1];
            3'd2: weight_out = w_flat[2];
            3'd3: weight_out = w_flat[3];
            3'd4: weight_out = w_flat[4];
            3'd5: weight_out = w_flat[5];
            3'd6: weight_out = w_flat[6];
            3'd7: weight_out = w_flat[7];
            default: weight_out = {WIDTH{1'b0}};
        endcase
    end

endmodule
