/* nrmenu_s3_v1 (A7S III 5.01, offline-emulated only, volatile RAM): freestanding AArch64 PB_BLOCK
 * behind the Video NR Mode native menu / My Menu / Custom Key item (leaf 0x5874450, rows 0xcce..0xcd2).
 *
 * Uses appFw.so's own _Z9dmm_allocjPj, _Z8dmm_freej, and sen_dma_transfer (resolved via dlsym) to
 * read/write only the verified 64-byte coprocessor NR lines:
 *   - CamNrv 3DNR:   0x145f41c (64B line 0x0145f400, word +7; adjacent words +6, +8 guarded == 0)
 *   - CamNrs/LIM28:  0x1a47d38 (64B line 0x01a47d00, word +14; adjacent word +15 guarded == 0)
 * Uses zve1#59 v2 async/cache-safe nr_get() (zero DMA / /dev/mem inside nr_avail() or nr_get()).
 * Sony's own stock setter/commit functions (0x1c802bc, 0x1c94d74) are NEVER referenced.
 * Zero flash writes, zero /setting/mode/ writes, zero /etc/ld.so.preload, zero /dev/pcidma.
 */
typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

typedef void *(*dlsym_t)(void *handle, const char *name);
typedef u32 *(*mode_t_)(void);
typedef u64 (*alloc_t)(u32 size, u32 *handle);
typedef u64 (*free_t)(u32 handle);
typedef u32 (*xfer_t)(u32 dir, u64 src, u64 dst, u32 size);
typedef int (*mktext_t)(void *table, const char *text, void *record_ptr);

#define MAGIC             0x534E5233u
#define APPFW_DLSYM       0x16d8d60UL
#define APPFW_SYSTEM_MODE 0x28b0d78UL
#define LIBOBJ_INST       0x170b60UL
#define LIBOBJ_MKTEXT     0x1200f0UL
#define LIBOBJ_IMPL       0x2d2160UL

#define LINE_NRV          0x0145f400ULL
#define WORD_NRV          7u
#define LINE_NRS          0x01a47d00ULL
#define WORD_NRS          14u

#define STATES            5u
#define NLABELS           5u
#define NONE              99u
#define READ              97u

struct label { u32 text_va, help_va, text, help; char s[16]; };

static const u32 ALIAS[STATES] = { 0xcceu, 0xccfu, 0xcd0u, 0xcd1u, 0xcd2u };
static const u32 NRV_VAL[STATES] = { 0x00000000u, 0x00000100u, 0x00000100u, 0x00000100u, 0x00000000u };
static const u32 NRS_VAL[STATES] = { 0x00000000u, 0x00000100u, 0x01000100u, 0x00000000u, 0x00000100u };

static const struct label LABELS[NLABELS] = {
    { 0x3f93f40u, 0x3f93f48u, 0x021c63d0u, 0x021c63ceu, "Stock NR" },
    { 0x3f93fc0u, 0x3f93fc8u, 0x021c63d2u, 0x021c63ceu, "NR Off" },
    { 0x3f94040u, 0x3f94048u, 0x021c63d4u, 0x021c63ceu, "NR+LIM Off" },
    { 0x3f940c0u, 0x3f940c8u, 0x021c63d6u, 0x021c63ceu, "3DNR Off" },
    { 0x3f94140u, 0x3f94148u, 0x021c63d8u, 0x021c63ceu, "Spatial Off" },
};

static const u32 G_INST[7] = { 0xd0000b00u, 0xf940b000u, 0xf100001fu, 0xd0000b00u, 0x9105a000u, 0x9a9f1000u, 0xd65f03c0u };
static const u32 G_MKTEXT[8] = { 0xa9bb7bfdu, 0x910003fdu, 0xa90153f3u, 0xaa0003f4u, 0xaa0103e0u, 0xa9025bf5u, 0xaa0103f5u, 0xaa0203f6u };

struct hdr {
    u32 magic, version;
    u64 base;
    u64 data;
    u32 e_avail, e_get, e_set, e_commit, rows, nrows;
    u32 e_cond, pad[3];
};

struct data {
    u32 staged, gets, commits, last, label, label_id, active, reserved1;
    u64 rec[2 * NLABELS];
};

__attribute__((section(".text.0hdr"), used)) static const volatile struct hdr H = {
    MAGIC, 1, 0, 0,
    NR_E_AVAIL, NR_E_GET, NR_E_SET, NR_E_COMMIT, 0, STATES,
    NR_E_COND, { 0, 0, 0 }
};

#define FN(type, addr) ((type)(H.base + (addr)))
#define DATA() ((volatile struct data *)H.data)

static inline long sc1(long n, long a)
{
    register long x8 __asm__("x8") = n, x0 __asm__("x0") = a;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8) : "memory", "cc");
    return x0;
}
static inline long sc2(long n, long a, long b)
{
    register long x8 __asm__("x8") = n, x0 __asm__("x0") = a, x1 __asm__("x1") = b;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1) : "memory", "cc");
    return x0;
}
static inline long sc3(long n, long a, long b, long c)
{
    register long x8 __asm__("x8") = n, x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2) : "memory", "cc");
    return x0;
}
static inline long sc4(long n, long a, long b, long c, long d)
{
    register long x8 __asm__("x8") = n, x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c, x3 __asm__("x3") = d;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3) : "memory", "cc");
    return x0;
}
static inline long sc6(long n, long a, long b, long c, long d, long e, long f)
{
    register long x8 __asm__("x8") = n, x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c;
    register long x3 __asm__("x3") = d, x4 __asm__("x4") = e, x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory", "cc");
    return x0;
}

static u32 sysmode(void)
{
    u32 *m = FN(mode_t_, APPFW_SYSTEM_MODE)();
    return m ? *m : 0u;
}

static u32 shooting(void)
{
    u32 m = sysmode();
    return m == 2 || m == 3;
}

__attribute__((noinline)) static u32 nr_rd(xfer_t xfer, u64 phys, volatile u32 *buf, u64 line)
{
    for (u32 k = 0; k < 16; k++) buf[k] = 0xeeeeeeeeu;
    return xfer(0, line, phys, 64);
}

__attribute__((noinline)) static u32 nr_lines(u32 target)
{
    static const char s_alloc[] = "_Z9dmm_allocjPj", s_free[] = "_Z8dmm_freej", s_xfer[] = "sen_dma_transfer";
    static const char s_mem[] __attribute__((aligned(8))) = "/dev/mem";
    dlsym_t dl = FN(dlsym_t, APPFW_DLSYM);
    alloc_t alloc = (alloc_t)dl(0, s_alloc);
    free_t dfree = (free_t)dl(0, s_free);
    xfer_t xfer = (xfer_t)dl(0, s_xfer);
    if (!alloc || !dfree || !xfer) return NONE;

    u32 handle = 0;
    u64 phys = alloc(4096, &handle);
    if (!phys) return NONE;
    u32 out = NONE;
    if (!(phys & 0x3fULL) && phys >= 0x400000000ULL && phys + 4096ULL <= 0x500000000ULL) {
        long fd = sc3(56, -100, (long)s_mem, 2 | 0x101000);
        if (fd >= 0) {
            u64 lead = phys & 0xfffULL, maplen = (lead + 4096ULL + 0xfffULL) & ~0xfffULL;
            long m = sc6(222, 0, (long)maplen, 3, 1, fd, (long)(phys - lead));
            if ((m & 0xfffL) == 0 && (u64)m < 0xfffffffffffff000ULL) {
                volatile u32 *buf = (volatile u32 *)(m + (long)lead);
                if (!nr_rd(xfer, phys, buf, LINE_NRV) && buf[6] == 0u && buf[8] == 0u) {
                    u32 cur_nrv = buf[WORD_NRV];
                    if (!nr_rd(xfer, phys, buf, LINE_NRS) && buf[15] == 0u) {
                        u32 cur_nrs = buf[WORD_NRS];
                        if (target == READ) {
                            for (u32 k = 0; k < STATES; k++) {
                                if (NRV_VAL[k] == cur_nrv && NRS_VAL[k] == cur_nrs) { out = k; break; }
                            }
                        } else if (target < STATES) {
                            u32 nrv_ok = (cur_nrv == NRV_VAL[target]);
                            if (!nrv_ok && !nr_rd(xfer, phys, buf, LINE_NRV) && buf[6] == 0u && buf[8] == 0u) {
                                buf[WORD_NRV] = NRV_VAL[target];
                                if (!xfer(1, phys, LINE_NRV, 64) && !nr_rd(xfer, phys, buf, LINE_NRV) && buf[WORD_NRV] == NRV_VAL[target])
                                    nrv_ok = 1;
                            }
                            u32 nrs_ok = (cur_nrs == NRS_VAL[target]);
                            if (!nrs_ok && !nr_rd(xfer, phys, buf, LINE_NRS) && buf[15] == 0u) {
                                buf[WORD_NRS] = NRS_VAL[target];
                                if (!xfer(1, phys, LINE_NRS, 64) && !nr_rd(xfer, phys, buf, LINE_NRS) && buf[WORD_NRS] == NRS_VAL[target])
                                    nrs_ok = 1;
                            }
                            if (nrv_ok && nrs_ok) out = target;
                        }
                    }
                }
                sc2(215, m, (long)maplen);
            }
            sc1(57, fd);
        }
    }
    dfree(handle);
    return out;
}

__attribute__((noinline)) static u32 label_make(void)
{
    static const char s_inst[] = "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv";
    static const char s_pm[] __attribute__((aligned(8))) = "/proc/self/mem";
    volatile struct data *d = DATA();
    u64 a = (u64)FN(dlsym_t, APPFW_DLSYM)(0, s_inst);
    u64 lb = a - LIBOBJ_INST;
    if (!a || (lb & 0xfffULL)) return 2;
    for (u32 k = 0; k < 7; k++)
        if (((const volatile u32 *)(lb + LIBOBJ_INST))[k] != G_INST[k]) return 2;
    for (u32 k = 0; k < 8; k++)
        if (((const volatile u32 *)(lb + LIBOBJ_MKTEXT))[k] != G_MKTEXT[k]) return 2;
    u64 impl = *(const volatile u64 *)(lb + LIBOBJ_IMPL);
    u64 table = impl ? *(const volatile u64 *)(impl + 0x20) : 0;
    if (!table) return 3;
    for (u32 k = 0; k < NLABELS; k++) {
        u32 t = *(const volatile u32 *)(H.base + LABELS[k].text_va);
        u32 h = *(const volatile u32 *)(H.base + LABELS[k].help_va);
        if (!(t == LABELS[k].text || (t >> 24) == 1) || !(h == LABELS[k].help || (h >> 24) == 1)) return 4;
    }
    long fd = sc3(56, -100, (long)s_pm, 2);
    if (fd < 0) return 5;
    u32 code = 1;
    for (u32 k = 0; k < NLABELS && code == 1; k++) {
        int id = ((mktext_t)(lb + LIBOBJ_MKTEXT))((void *)table, LABELS[k].s, (void *)&d->rec[2 * k]);
        if (id == -1 || ((u32)id >> 24) != 1) { code = 3; break; }
        if (!k) d->label_id = (u32)id;
        volatile u32 v = (u32)id;
        if (sc4(68, fd, (long)&v, 4, (long)(H.base + LABELS[k].text_va)) != 4 || sc4(68, fd, (long)&v, 4, (long)(H.base + LABELS[k].help_va)) != 4)
            code = 5;
    }
    sc1(57, fd);
    return code;
}

static void label(void)
{
    volatile struct data *d = DATA();
    if (d->label) return;
    d->label = 9;
    d->label = label_make();
}

u32 nr_avail(void)
{
    label();
    return !shooting();
}

u32 nr_cond(void)
{
    return 1;
}

u32 nr_get(void)
{
    volatile struct data *d = DATA();
    label();
    u32 s = d->staged;
    d->gets++;
    if (s) return s - 1u;
    u32 cur = d->active;
    return cur < STATES ? cur : 0u;
}

void nr_set(u32 raw)
{
    label();
    if (raw < STATES) DATA()->staged = raw + 1;
}

u32 nr_commit(u32 alias)
{
    volatile struct data *d = DATA();
    label();
    u32 t = NONE;
    for (u32 k = 0; k < STATES; k++)
        if (ALIAS[k] == alias) t = k;
    d->staged = 0;
    d->commits++;
    if (t >= STATES || !shooting()) return 0;
    u32 r = nr_lines(t);
    d->last = r;
    if (r == t) {
        d->active = t;
        return 1;
    }
    return 0;
}
