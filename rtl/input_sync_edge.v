module input_sync_edge (
    input  wire clk,
    input  wire rst_n,
    input  wire async_in,
    output wire sync_level,
    output wire rising_edge
);
    reg [2:0] sync_reg;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            sync_reg <= 3'b000;
        else
            sync_reg <= {sync_reg[1:0], async_in};
    end

    assign sync_level  = sync_reg[1];
    assign rising_edge = sync_reg[1] & ~sync_reg[2];
endmodule
