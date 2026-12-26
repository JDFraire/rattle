// SPDX-License-Identifier: Apache-2.0
// Privileged RT1062 MMIO adapter. No runtime, SDK headers or allocator.
// Public operations enter with a profile and a generation, never an address.
#include <stdint.h>
typedef uint32_t U;
typedef uint16_t H;
typedef uint8_t B;
#define RAM __attribute__((section(".gpio_ram")))
#define W(a) (*(volatile U *)(uintptr_t)(a))
#define R(a) (*(volatile H *)(uintptr_t)(a))
#define BYTE(a) (*(volatile B *)(uintptr_t)(a))
#define BIT(i) (1u << (i))
#define PWM(m) (0x403dc000u + (m)*0x4000u)
#define SM(u) (PWM((u)/4) + 96*((u)%4))
#define XF 161u
#define ISER 0xe000e100u
#define IPR 0xe000e400u
#define BARRIER() __asm volatile("dsb sy" ::: "memory")
struct Pad { U mux, alt, ctl; };
struct Plan { B unit, mode; struct Pad pin[2]; };
#include WAVE_TABLE
#define PACED (COUNT-4u)
extern U wave_dma_start(U,U,U,U), wave_dma_stop(U,U,U,U);
static RAM B transferring[4];
extern U owners[], resource_permit(U,U), resource_claim(U), resource_release(U,U);
extern void resource_reset(void);
extern U pwm_top(U), pwm_span(U,U), wave_insert(U,U,U), wave_hits(U,U,U);
extern U xbar_a(U), xbar_b(U), wave_probe(U,U), wave_close(U,U);
RAM B wave_held[COUNT];
struct Counter {
    U mux[2], pad[2], events;
    B links, state, div;
    H dead;
};
static RAM struct Counter counters[16];
static RAM B active[4], edges[4], pending[4], saved[160], subscribers[160];
static const B irq_base[4] = {102,137,142,147};
static const B xgate[3] = {22,24,14};

static U lock(void) {
    U old;
    __asm volatile("mrs %0,primask\n cpsid i" : "=r"(old) :: "memory");
    return old;
}
static U leave(U old, U result) {
    __asm volatile("dsb sy\n msr primask,%0" :: "r"(old) : "memory");
    return result;
}
static U powered(U addr,U shift) { return ((W(addr)>>shift)&3)==3; }
static U owns(U p,U key) { return p<COUNT && resource_permit(owners[p],key); }
static U bank(U irq) { return ISER + 4*(irq/32); }
static U free_irq(U irq) {
    U a=bank(irq), mask=BIT(irq%32);
    if (subscribers[irq]) return (W(a)&mask) && BYTE(IPR+irq)==128;
    return !((W(a)|W(a+256))&mask);
}
static U listen(U irq) {
    U a=bank(irq), mask=BIT(irq%32);
    if (!subscribers[irq]++) {
        saved[irq]=BYTE(IPR+irq);
        BYTE(IPR+irq)=128;
        BARRIER();
        W(a)=mask;
    }
    BARRIER();
    return (W(a)&mask) && BYTE(IPR+irq)==128;
}
static U unlisten(U irq) {
    if (!subscribers[irq]) return 1;
    if (subscribers[irq]>1) { --subscribers[irq]; return 1; }
    U a=bank(irq), mask=BIT(irq%32);
    W(a+128)=mask;
    __asm volatile("dsb sy\n isb" ::: "memory");
    if (W(a)&mask) return 0;
    W(a+384)=mask;
    BYTE(IPR+irq)=saved[irq];
    if (BYTE(IPR+irq)!=saved[irq]) return 0;
    subscribers[irq]=0;
    return 1;
}

// Two destinations per 16-bit register. Never echo either W1C status.
static U block(U p) { return p<129 ? 0 : p<145 ? 1 : 2; }
static U dest(U p) { return p<129 ? p+2*(p>=24) : (p-129)%16; }
static U xb(U b) { return 0x403bc000u+b*0x4000u; }
static U clock_ok(U m);
static U xclock(U b) { return powered(0x400fc070u,xgate[b]); }
static U lane(U a,U d) { return (R(a)>>((d&1)*8))&255; }
static void select_lane(U a,U d,U v,U ctrl) {
    U shift=(d&1)*8;
    R(a)=wave_insert(R(a),(ctrl?0x0f0fu:0xffffu)&~(255u<<shift),v<<shift);
}
static U from_pwm(U b,U src) {
    U first=b?20:40;
    return src>=first && src<first+16 ? src-first : 16;
}
static U fault_sink(U b,U d) {
    if (b) return 4;
    // XBARA1 37/38 feed FAULT2/3 of all four modules (RM table 4-8).
    if (d==37 || d==38) return 5;
    if (d==35 || d==36) return 0;
    if (d==49 || d==50) return 1;
    if (d==56 || d==57) return 2;
    if (d==63 || d==64) return 3;
    return 4;
}
static U fault_busy(U m) {
    if (m==5) return active[0] || active[1] || active[2] || active[3];
    return m<4 && active[m];
}
static U control(U p) { return xb(0)+132+(p&~1u); }
static void edge_service(U p) {
    if (!edges[p] || !xclock(0)) return;
    U a=control(p), v=lane(a,p);
    if ((v&18)==18) {
        select_lane(a,p,(v&15)|16,1);
        pending[p]=pending[p]?3:1;
    }
}
U xbar_connect(U p,U key,U src,U edge) {
    U old=lock();
    U id=p, dma=p>=PACED;
    if (dma) p-=PACED;
    if (p>=XF || !owns(id,key) || wave_held[id] || edge>3 || (edge && p>=4)
        || (dma && !edge)) return leave(old,0);
    U b=block(p), d=dest(p), a=xb(b)+(d&~1u), irq=116+p/2;
    U unit=from_pwm(b,src), m=fault_sink(b,d);
    if (!(b?xbar_b(src):xbar_a(src)) || !xclock(b) || lane(a,d)
        || (p<4 && lane(control(p),p)) || (edge && !dma && !free_irq(irq))
        || fault_busy(m) || (m!=4 && unit<16)
        || (unit<16 && (counters[unit].state!=1 || !clock_ok(unit/4)))) return leave(old,0);
    U result=dma?wave_dma_start(id,key,p,512):1;
    if (!result) return leave(old,0);
    if (dma) transferring[p]=1;
    wave_held[id]=src;
    if (unit<16) ++counters[unit].links;
    if (result!=1) return leave(old,4);
    select_lane(a,d,src,0);
    if (lane(a,d)!=src) return leave(old,4);
    if (dma) {
        select_lane(control(p),p,edge*4+1,1);
        if ((lane(control(p),p)&15)!=edge*4+1) return leave(old,4);
    } else if (edge) {
        edges[p]=edge;
        U ok=listen(irq);
        select_lane(control(p),p,edge*4+2,1);
        if (!ok || (lane(control(p),p)&15)!=edge*4+2) return leave(old,4);
    }
    return leave(old,1);
}
U xbar_events(U p,U key) {
    U old=lock(), v=0;
    if (p<4 && owns(p,key) && edges[p] && xclock(0)) {
        edge_service(p);
        v=pending[p]; pending[p]=0;
    }
    return leave(old,v);
}
U xbar_stop(U p,U key) {
    U old=lock();
    U id=p, dma=p>=PACED, status=1;
    if (dma) p-=PACED;
    if (p>=XF || !owns(id,key) || !wave_held[id]) return leave(old,0);
    U b=block(p), d=dest(p), a=xb(b)+(d&~1u), m=fault_sink(b,d);
    U unit=from_pwm(b,wave_held[id]);
    if (!xclock(b) || fault_busy(m)) return leave(old,0);
    if (p<4 && (dma || edges[p])) {
        select_lane(control(p),p,0,1);
        BARRIER();
        select_lane(control(p),p,16,1);
        if (lane(control(p),p)) return leave(old,4);
        if (!dma && !unlisten(116+p/2)) return leave(old,4);
        if (dma && transferring[p]) {
            U result=wave_dma_stop(id,key,p,0);
            if (result!=1 && result!=3) return leave(old,4);
            transferring[p]=0;
            if (result==3) pending[p]=3;
        }
        if (dma) status=pending[p]==3?3:1;
        edges[p]=0;
    }
    select_lane(a,d,0,0);
    if (lane(a,d)) return leave(old,4);
    if (unit<16) --counters[unit].links;
    if (p<4) pending[p]=0;
    wave_held[id]=0;
    return leave(old,status);
}

#define OUT(m) R(PWM(m)+384)
#define MC(m) R(PWM(m)+392)
#define FC(m) R(PWM(m)+396)
#define FS(m) R(PWM(m)+398)
static U clock_ok(U m) { return powered(0x400fc078u,16+2*m); }
static U pins_ok(const struct Plan *q) {
    return !q->mode || (W(0x400fc078u)&60)==60;
}
static U enables(U u) { return 0x111u<<(u%4); }
// LDOK is W1S. Replaying a sibling's transient LDOK could reload it twice.
static void master(U m,U clear,U set) { MC(m)=wave_insert(MC(m),0xff00u&~clear,set); }

// Explicit board-level choice: active-high fault inputs, full-cycle recovery.
// Only allowed while every output and counter in this module is idle.
U pwm_ack(U p,U key) {
    U old=lock();
    if (p<XF || p>=PACED || !owns(p,key)) return leave(old,0);
    U m=plans[p-XF].unit/4;
    if (active[m] || !clock_ok(m) || (MC(m)&0xf0f) || OUT(m)
        || (FC(m) && FC(m)!=0xf000)) return leave(old,0);
    FC(m)=0xf000;
    BARRIER();
    if (FC(m)!=0xf000 || (FS(m)&0xf00)) return leave(old,4);
    FS(m)=0xff;
    BARRIER();
    return leave(old,(FS(m)&0xfff)==0xf0?1:4);
}
static void trip(U m) {
    // Leave FFLAG latched until all subscribers have stopped and explicitly ack.
    FC(m)=0xf000;
    for (U u=m*4;u<m*4+4;u++) {
        struct Counter *c=&counters[u];
        if (!c->state) continue;
        OUT(m)&=~enables(u);
        R(SM(u)+38)=0;
        R(SM(u)+42)=0;
        master(m,BIT(8+u%4),BIT(4+u%4));
        c->events|=0x8000u|(FS(m)&15);
        c->state=2;
    }
}
static void pwm_service(U u) {
    U m=u/4,s=SM(u);
    struct Counter *c=&counters[u];
    if (c->state!=1 || !clock_ok(m)) return;
    if (FS(m)&0xf0f) { trip(m); return; }
    U bits=wave_hits(R(s+36),R(s+38),0x3000);
    if (bits) {
        R(s+36)=bits;
        if (c->events&bits) c->events|=0x4000;
        c->events|=bits;
        if (bits&0x2000) trip(m);
    }
}
void wave_dispatch(U irq) {
    U old=lock();
    if (irq==116 || irq==117) {
        U first=(irq-116)*2;
        edge_service(first); edge_service(first+1);
    } else {
        for (U m=0;m<4;m++) {
            U n=irq-irq_base[m];
            if (n<4) pwm_service(4*m+n);
            if (n==4 && active[m] && clock_ok(m) && (FS(m)&0xf0f)) trip(m);
        }
    }
    leave(old,0);
}
static U pad_count(const struct Plan *q) { return q->mode==4 ? 2 : !!q->mode; }
static U pads(const struct Plan *q,struct Counter *c,U start) {
    for (U i=0;i<pad_count(q);i++) {
        const struct Pad *pin=q->pin+i;
        U mux=start?pin->alt:c->mux[i], ctl=start?0x30:c->pad[i];
        W(pin->ctl)=ctl;
        W(pin->mux)=mux;
        BARRIER();
        if (W(pin->mux)!=mux || W(pin->ctl)!=ctl) return 0;
    }
    return 1;
}
static U program(const struct Plan *q,U top,U high) {
    U u=q->unit, m=u/4, s=SM(u), bit=BIT(u%4);
    U x=q->mode==3 ? top-high : top/2;
    R(s+10)=x; R(s+14)=top;
    R(s+18)=0; R(s+22)=high;
    R(s+26)=0; R(s+30)=high;
    BARRIER();
    if (R(s+10)!=x || R(s+14)!=top || R(s+18) || R(s+22)!=high || R(s+26) || R(s+30)!=high)
        return 0;
    master(m,0,bit);
    BARRIER();
    return (MC(m)&bit) || !(R(s+36)&0x4000);
}
static U arm(U p,U key,U config,U high,U update) {
    U old=lock();
    if (p<XF || p>=PACED || !owns(p,key)) return leave(old,0);
    const struct Plan *q=&plans[p-XF];
    U u=q->unit,m=u/4,s=SM(u),bit=BIT(u%4), irq=irq_base[m]+u%4;
    U ticks=config&0x1ffff, dead=(config>>17)&2047, div=config>>28;
    U top=pwm_top(ticks);
    struct Counter *c=&counters[u];
    if (div>7 || (q->mode==4 ? !dead : !!dead) || !top || high>top
        || !pwm_span(high,dead) || !pwm_span(ticks-high,dead)
        || !clock_ok(m) || !pins_ok(q)) return leave(old,0);
    if (update) {
        if (!wave_held[p] || c->state!=1 || c->dead!=dead || c->div!=div
            || (MC(m)&bit) || !(MC(m)&(bit<<8))) return leave(old,0);
        if (!(FS(m)&0xf0f) && program(q,top,high) && !(FS(m)&0xf0f)) return leave(old,1);
        trip(m);
        return leave(old,4);
    }
    if (wave_held[p] || c->state || (MC(m)&(bit*0x1101)) || (OUT(m)&enables(u))
        || (R(PWM(m)+386)&enables(u)) || (R(PWM(m)+390)&(15u<<(4*(u%4))))
        || R(s+38) || R(s+40) || R(s+42) || R(s+52) || R(s+56) || R(s+60)
        || (R(s+44)&4095)!=4095 || FC(m)!=(active[m]?0xf00f:0xf000)
        || (FS(m)&0xfff)!=0xf0 || !free_irq(irq) || !free_irq(irq_base[m]+4))
        return leave(old,0);
    for (U i=0;i<pad_count(q);i++) {
        c->mux[i]=W(q->pin[i].mux); c->pad[i]=W(q->pin[i].ctl);
    }
    wave_held[p]=1; c->state=3; c->dead=dead; c->div=div;
    ++active[m];
    U ok=listen(irq);
    ok &= listen(irq_base[m]+4);
    if (!ok) return leave(old,4);
    FC(m)=0xf00f;
    R(s+4)=q->mode==4?0:0x2000;
    R(s+6)=0x400|(div<<4);
    R(s+2)=0;
    R(s+32)=0; R(s+34)=0;
    R(s+48)=dead; R(s+50)=dead;
    R(s+42)=2; // VAL1, local end-of-period pulse.
    if (FC(m)!=0xf00f || R(s+4)!=(q->mode==4?0:0x2000)
        || R(s+6)!=(0x400|(div<<4)) || R(s+2) || R(s+32)
        || (R(s+34)&0x73f) || R(s+48)!=dead || R(s+50)!=dead || R(s+42)!=2
        || !program(q,top,high) || !pads(q,c,1)) return leave(old,4);
    master(m,0,bit<<8);
    BARRIER();
    R(s+36)=0x3000;
    R(s+38)=0x3000;
    if (!(MC(m)&(bit<<8)) || R(s+38)!=0x3000 || (FS(m)&0xf0f)) {
        trip(m); return leave(old,4);
    }
    static const H masks[]={0,256,16,1,272};
    U outputs=bit*masks[q->mode];
    OUT(m)|=outputs;
    BARRIER();
    if ((OUT(m)&enables(u))!=outputs || (FS(m)&0xf0f)) {
        trip(m); return leave(old,4);
    }
    c->state=1;
    return leave(old,1);
}
U pwm_start(U p,U key,U config,U high) { return arm(p,key,config,high,0); }
U pwm_update(U p,U key,U config,U high) { return arm(p,key,config,high,1); }
U pwm_events(U p,U key) {
    U old=lock(),v=0;
    if (p>=XF && p<PACED && owns(p,key) && wave_held[p]) {
        U u=plans[p-XF].unit;
        pwm_service(u);
        v=counters[u].events; counters[u].events=0;
    }
    return leave(old,v);
}
U pwm_stop(U p,U key) {
    U old=lock();
    if (p<XF || p>=PACED || !owns(p,key) || !wave_held[p]) return leave(old,0);
    const struct Plan *q=&plans[p-XF];
    U u=q->unit,m=u/4,s=SM(u),bit=BIT(u%4),irq=irq_base[m]+u%4;
    struct Counter *c=&counters[u];
    if (c->links || !clock_ok(m) || !pins_ok(q)) return leave(old,0);
    c->state=3;
    OUT(m)&=~enables(u);
    R(s+38)=0; R(s+42)=0;
    master(m,bit<<8,bit<<4);
    BARRIER();
    if ((OUT(m)&enables(u)) || R(s+38) || R(s+42) || (MC(m)&(bit*257)))
        return leave(old,4);
    R(s+36)=0x3000;
    if (!pads(q,c,0) || !unlisten(irq)) return leave(old,4);
    if (active[m]==1) FC(m)=0xf000;
    if ((active[m]==1 && FC(m)!=0xf000) || !unlisten(irq_base[m]+4)) return leave(old,4);
    --active[m];
    c->state=0; c->events=0; wave_held[p]=0;
    return leave(old,1);
}
extern void wave_pass(void), wave_fail(void);
void wave_boot(void) {
    resource_reset();
    U pulse=resource_claim(XF), route=resource_claim(0);
    if (pulse && route && pwm_ack(XF,pulse)==1 && wave_probe(pulse,route)==1) {
        for (U n=0;n<100000;n++) {
            if (xbar_events(0,route)) {
                if (wave_close(pulse,route)==1) wave_pass();
                break;
            }
        }
    }
    if (route) { xbar_stop(0,route); resource_release(0,route); }
    if (pulse) { pwm_stop(XF,pulse); resource_release(XF,pulse); }
    wave_fail();
}
