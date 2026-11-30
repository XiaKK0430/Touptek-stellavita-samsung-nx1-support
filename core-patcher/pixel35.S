.syntax unified
.arm
.fpu vfpv3-d16
.section .text.nx1_pixel_size,"ax",%progbits
.balign 8

.global nx1_pixel_size
.type nx1_pixel_size,%function
nx1_pixel_size:
    ldr r1,[r0,#12]
    cmp r1,#11
    bne .Loriginal
    ldr ip,[r0,#8]
    .set index,0
    .irp value,83,97,109,115,117,110,103,32,78,88,49
        ldrb r1,[ip,#index]
        cmp r1,#\value
        bne .Loriginal
        .set index,index+1
    .endr
    vldr d0,.Lnominal_pitch_um
    bx lr
.Loriginal:
    ldr pc,.Loriginal_getter
.Loriginal_getter:
    .word 0x7a588
.balign 8
.Lnominal_pitch_um:
    .double 3.63
.size nx1_pixel_size,.-nx1_pixel_size
.section .note.GNU-stack,"",%progbits
