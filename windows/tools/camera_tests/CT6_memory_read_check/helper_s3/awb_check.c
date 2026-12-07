/* A7S III 5.01 awb_fx2_s3_v1 (FX2-style AWB Priority tuning) state checker. READ-ONLY.
 * Reuses s3read.c (unmodified) for syscalls, output, and the single read-only
 * coprocessor transfer call (direction 0: coprocessor -> main memory).
 * Reads all 3 guards and all 3 cpapp-b.bin word sites and reports READY (stock),
 * APPLIED (target), or NOT READY. Zero write paths.
 * OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE.
 */
#define constructor unused
#include "s3read.c"
#undef constructor
#include "expected_words_awb_fx2_s3_v1.h"

static void put32(u32 v)
{
    u8 b[4] = { (u8)(v >> 24), (u8)(v >> 16), (u8)(v >> 8), (u8)v };
    puts_("0x"); puthex(b, 4);
}

static void check_cp(void)
{
    u32 handle = 0;
    cp_phys = cam_dmm_alloc(CP_PAGE, &handle);
    if (!cp_phys) { puts_("!! buffer allocation failed\n"); return; }
    if ((cp_phys & 0x3f) || cp_phys < RAM_LO || cp_phys + CP_PAGE > RAM_HI) {
        puts_("!! buffer address not usable\n");
        cam_dmm_free(handle);
        return;
    }
    i64 fd = sys_open("/dev/mem", F_RDONLY_SYNC, 0);
    if (fd < 0) { puts_("!! /dev/mem open failed\n"); cam_dmm_free(handle); return; }
    u64 lead = cp_phys & 0xfff, maplen = (lead + CP_PAGE + 0xfff) & ~0xfffUL;
    i64 m = sys_mmap_ro((int)fd, maplen, cp_phys - lead);
    if (m == -1) { puts_("!! mmap of the buffer failed\n"); sys_close((int)fd); cam_dmm_free(handle); return; }
    cp_buf = (const u8 *)m + lead;
    cp_ok = 1;

    u32 g_ok = 0, g_total = (u32)(sizeof ram_guards / sizeof ram_guards[0]);
    u32 read_err = 0;
    for (u32 i = 0; i < g_total; i++) {
        u8 buf[16];
        if (!cp_bytes(ram_guards[i].address, buf, ram_guards[i].len)) {
            puts_("guard "); put32(ram_guards[i].address); puts_(" READ_FAIL\n");
            read_err++;
            continue;
        }
        if (same(buf, ram_guards[i].bytes, ram_guards[i].len)) {
            g_ok++;
        } else {
            puts_("guard "); put32(ram_guards[i].address); puts_(" MISMATCH ");
            puthex(buf, ram_guards[i].len); puts_("\n");
        }
    }
    puts_("guards "); putnum(g_ok); puts_("/"); putnum(g_total); puts_("\n");

    u32 w_total = (u32)(sizeof ram_words / sizeof ram_words[0]);
    u32 n_stock = 0, n_target = 0, n_other = 0;
    for (u32 i = 0; i < w_total; i++) {
        u8 buf[4];
        puts_("site "); put32(ram_words[i].address); puts_(" ");
        if (!cp_bytes(ram_words[i].address, buf, 4)) {
            puts_("READ_FAIL\n");
            read_err++;
            continue;
        }
        if (same(buf, ram_words[i].stock, 4)) {
            puts_("STOCK\n");
            n_stock++;
        } else if (same(buf, ram_words[i].changed, 4)) {
            puts_("TARGET\n");
            n_target++;
        } else {
            puts_("OTHER "); puthex(buf, 4); puts_("\n");
            n_other++;
        }
    }
    puts_("sites stock="); putnum(n_stock); puts_(" target="); putnum(n_target);
    puts_(" other="); putnum(n_other); puts_(" total="); putnum(w_total); puts_("\n");

    if (read_err) {
        puts_("== level 15 verdict: NOT READY: read error\n");
    } else if (g_ok != g_total) {
        puts_("== level 15 verdict: NOT READY: guard mismatch\n");
    } else if (n_stock == w_total) {
        puts_("== level 15 verdict: READY: all guards and sites stock\n");
    } else if (n_target == w_total) {
        puts_("== level 15 verdict: APPLIED: all guards and sites target\n");
    } else {
        puts_("== level 15 verdict: NOT READY: partial or foreign state\n");
    }

    sys_munmap((void *)m, maplen);
    sys_close((int)fd);
    cam_dmm_free(handle);
}

__attribute__((constructor)) static void awb_check_ctor(void)
{
    i64 fd = sys_open(RESULT_PATH, F_NEW, 0600);
    if (fd < 0) return;
    out_fd = (int)fd;
    puts_("readcheck 1 level 15\n");
    puts_("== level 15: check (read-only) awb_fx2_s3_v1\n");
    check_cp();
    puts_("== done\n");
    sys_close((int)fd);
    out_fd = -1;
}
