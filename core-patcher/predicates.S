.syntax unified
.arm
.section .text.own_predicates,"ax",%progbits
.balign 4

// Only the exact11 readable bytes are touched; no terminator or owning mutation.
.macro EXACT_NAME base, byte, miss
    ldr \byte,[\base,#12]
    cmp \byte,#11
    bne \miss
    ldr ip,[\base,#8]
    .set index,0
    .irp value,83,97,109,115,117,110,103,32,78,88,49
        ldrb \byte,[ip,#index]
        cmp \byte,#\value
        bne \miss
        .set index,index+1
    .endr
.endm

.global own_scalar_leaf
.type own_scalar_leaf,%function
own_scalar_leaf:
    EXACT_NAME r0,r1,.Lscalar_miss
    mov r0,#1
    bx lr
.Lscalar_miss:
    ldr pc,own_scalar_tail
.global own_scalar_tail
.type own_scalar_tail,%object
own_scalar_tail:
    .word 0
.size own_scalar_tail,4
.size own_scalar_leaf,.-own_scalar_leaf

.global own_priority_leaf
.type own_priority_leaf,%function
own_priority_leaf:
    EXACT_NAME r6,r0,.Lpriority_miss
    mov r0,r3
    mov r3,#0
    ldr pc,own_priority_normal_tail
.Lpriority_miss:
    mov r0,r3
    cmp r0,r3
    ldr pc,own_priority_miss_tail
.global own_priority_normal_tail
.type own_priority_normal_tail,%object
own_priority_normal_tail:
    .word 0
.size own_priority_normal_tail,4
.global own_priority_miss_tail
.type own_priority_miss_tail,%object
own_priority_miss_tail:
    .word 0
.size own_priority_miss_tail,4
.size own_priority_leaf,.-own_priority_leaf
.section .note.GNU-stack,"",%progbits
