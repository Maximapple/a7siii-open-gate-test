// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
/* Freestanding AArch64 AP UIPC/ISP hook blob for user3dlut_ap_s3_v1 (ILCE-7SM3 5.01).
 *
 * Unlike A7 IV 6.02, A7S III 5.01 already ships Sony's native CP Infra 0x4151..0x4154,
 * Task 160, and UserLUT/VFX MLUT handlers intact in cpapp-b.bin ROM.
 * This cave blob:
 *  1. Synchronizes S-Log3 Picture Profile (0x4056), DRO=OFF (0x4010), Creative Look=OFF
 *     (0x402F), and Base ISO 800 (0x4029 pp_min=20, pp_max=41) for BOTH Log Shooting
 *     and PPLUT1..4 (PP12..PP15) across single UIPC commands and Bulk 0x4063.
 *  2. Drives native CP 0x4151 (apply_mode=0 Rec+Monitor) & 0x4153 (out0..out4=1)
 *     when PPLUT1..4 is active with Log Shooting OFF.
 *
 * 100% volatile RAM-only. OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
 */
#include <stdint.h>

typedef uint32_t u32;
typedef uint64_t u64;

#define INFRA_CP_DEST 0x90030001u

extern void ap_uipc_trace(u32 cmd_id, const void *payload, u64 sz);
extern int  ap_infra_exec_wait(u32 dest, const void *msg, u64 sz, u64 r3, u32 r4, u64 r5);
extern u32  ap_is_movie_mode(u32 shoot_mode);

/* Verified ILCE-7SM3 5.01 appFw.so model globals (0x7F64A60 + field offsets) */
extern volatile u32 g_still_movie_switch __attribute__((visibility("hidden"))); /* 0x07F70E00 */
extern volatile u32 g_direct_rec         __attribute__((visibility("hidden"))); /* 0x07F79618 */
extern volatile u32 g_log_shooting       __attribute__((visibility("hidden"))); /* 0x07F834B0 */
extern volatile u32 g_setting_gamut      __attribute__((visibility("hidden"))); /* 0x07F834D8 */
extern volatile u32 g_setting_gamut2     __attribute__((visibility("hidden"))); /* 0x07F83540 */
extern volatile u32 g_iso                __attribute__((visibility("hidden"))); /* 0x07F85018 */
extern volatile u32 g_picture_prof       __attribute__((visibility("hidden"))); /* 0x07F85808 */
extern volatile u32 g_shoot_mode         __attribute__((visibility("hidden"))); /* 0x07F99B78 */
extern volatile u32 g_iso_min            __attribute__((visibility("hidden"))); /* 0x07FC5BC0 */
extern volatile u32 g_iso_max            __attribute__((visibility("hidden"))); /* 0x07FC5C98 */

/* Private scratch .bss state (0x08EB0000..0x08EB000F): [2]=active, [3]=seq_tok */
extern volatile u32 g_lut_isp_state[4]   __attribute__((visibility("hidden")));

__attribute__((section(".text.lut_isp"), noinline))
static u32 next_tok(void) {
    u32 t = g_lut_isp_state[3] + 1u;
    g_lut_isp_state[3] = t;
    return t | 0x80000000u;
}

/* Fill exact Sony 48-byte 0x4056 set_param_picture_profile_msg payload (msg+8..msg+55). */
__attribute__((section(".text.lut_isp"), noinline))
static void fill_pp_payload(uint8_t *p, u32 on, u32 gamut_cine) {
    for (u32 i = 0u; i < 48u; ++i)
        p[i] = 0u;
    p[16] = 1u;  /* black_gamma_range = Middle */
    p[20] = 4u;  /* knee_max_point    = 100% */
    p[21] = 1u;  /* knee_sensitivity  = Mid */
    p[22] = 8u;  /* knee_point        = 95% */
    p[27] = 2u;  /* detail_bw_balance = Type3 */
    p[28] = 7u;  /* detail_limit      = 7 */
    if (on) {
        p[0]  = gamut_cine ? 11u : 10u; /* color_mode = S-Gamut3.Cine(11) / S-Gamut3(10) */
        p[18] = 12u;                    /* gamma      = S-Log3(12) */
        p[23] = 5u;                     /* knee_slope = +5 */
        p[25] = 0xF9u;                  /* detail     = -7 */
        p[46] = 1u;                     /* pp_enable  = ON */
    }
}

__attribute__((section(".text.lut_iso"), noinline))
static void patch_iso_slog3(uint8_t *p) {
    if (p[1] && p[1] < 20u)
        p[1] = 20u; /* auto_min >= ISO 800 */
    if (p[2] && p[2] < 20u)
        p[2] = 20u; /* auto_max >= ISO 800 */
    p[3] = 20u;     /* pp_min = ISO 800 */
    p[4] = 41u;     /* pp_max = ISO 102400 */
}

__attribute__((section(".text.lut_iso"), noinline))
static u32 iso_to_wire(u32 v) {
    return ((v - 1u) < 41u) ? (v + 6u) : 0u;
}

__attribute__((section(".text.lut_iso"), noinline))
static void send_iso_uipc(u32 tok, u32 on) {
    union {
        u32 w[4];
        uint8_t b[16];
    } iso;
    iso.w[0] = 0x40290005u;
    iso.w[1] = tok;
    iso.w[2] = 0u;
    iso.w[3] = 0u;
    iso.b[8]  = iso_to_wire(g_iso);
    iso.b[9]  = iso_to_wire(g_iso_min);
    iso.b[10] = iso_to_wire(g_iso_max);
    if (on)
        patch_iso_slog3(&iso.b[8]);
    ap_uipc_trace(0x4029u, &iso.b[8], 8u);
    (void)ap_infra_exec_wait(INFRA_CP_DEST, iso.b, 16u, 0u, 0u, 0u);
}

__attribute__((section(".text.lut_isp"), noinline))
static void send_u32_infra(u32 cmd_id, u32 tok, u32 val) {
    u32 msg[3];
    msg[0] = (cmd_id << 16) | 5u;
    msg[1] = tok;
    msg[2] = val;
    ap_uipc_trace(cmd_id, &msg[2], 4u);
    (void)ap_infra_exec_wait(INFRA_CP_DEST, msg, 12u, 0u, 0u, 0u);
}

__attribute__((section(".text.lut_isp"), noinline))
static void send_pplut_cp_uipc(u32 tok, u32 on) {
    u32 m53[4] = { 0x41530005u, tok, on ? 0x01010101u : 0u, on ? 1u : 0u };
    ap_uipc_trace(0x4153u, &m53[2], 8u);
    (void)ap_infra_exec_wait(INFRA_CP_DEST, m53, 16u, 0u, 0u, 0u);

    u32 m51[4] = { 0x41510005u, tok, on ? 0x0000000Bu : 0x0000030Bu, 0u };
    ap_uipc_trace(0x4151u, &m51[2], 8u);
    (void)ap_infra_exec_wait(INFRA_CP_DEST, m51, 16u, 0u, 0u, 0u);
}

__attribute__((section(".text.lut_param"), noinline))
static u32 resolve_rec_gamut(void) {
    u32 g = g_setting_gamut;
    return (g == 2u) ? g_setting_gamut2 : g;
}

__attribute__((section(".text.lut_param"), noinline))
static u32 is_log_isp_active(u32 *out_cine) {
    if (g_still_movie_switch != 1u || !g_direct_rec || !ap_is_movie_mode(g_shoot_mode))
        return 0u;
    u32 pp = g_picture_prof;
    u32 log = g_log_shooting;
    if (!log && (pp - 12u) >= 4u)
        return 0u;
    if (out_cine)
        *out_cine = !log || resolve_rec_gamut() == 0u;
    return 1u;
}

/* Hook at 0x0355A750 (BL ap_uipc_trace inside PP4056) */
void ap_pp_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    u32 cine = 1u;
    if (is_log_isp_active(&cine) && payload && sz >= 48u) {
        if (payload[46] == 0u)
            fill_pp_payload(payload, 1u, cine);
        if (!g_lut_isp_state[2]) {
            u32 tok = next_tok();
            g_lut_isp_state[2] = 1u;
            send_u32_infra(0x4010u, tok, 0u);
            send_u32_infra(0x402Fu, tok, 0xFFu);
            send_iso_uipc(tok, 1u);
            if (!g_log_shooting)
                send_pplut_cp_uipc(tok, 1u);
        }
    } else if (g_lut_isp_state[2]) {
        u32 tok = next_tok();
        g_lut_isp_state[2] = 0u;
        send_iso_uipc(tok, 0u);
        if (!g_log_shooting)
            send_pplut_cp_uipc(tok, 0u);
    }
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x0355B2C8 (BL ap_uipc_trace inside CL402F) */
void ap_cl_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (is_log_isp_active(0) && payload && sz >= 4u)
        payload[0] = 0xFFu;
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x0355C478 (BL ap_uipc_trace inside ISO4029) */
void ap_iso_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (is_log_isp_active(0) && payload && sz >= 8u)
        patch_iso_slog3(payload);
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x0355DB58 (BL ap_uipc_trace inside DRO4010) */
void ap_dro_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (is_log_isp_active(0) && payload && sz >= 4u)
        payload[0] = 0u;
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x03554618 (BL ap_uipc_trace inside SetLutParam 0x4151) */
void ap_lut_param_4151_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (!g_log_shooting && is_log_isp_active(0) && payload && sz >= 4u)
        payload[1] = 0u; /* PPLUT1..4 -> apply_mode=0 (bake Rec out0 + Monitor out1..3) */
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x0355469C (BL ap_uipc_trace inside SetDisplayLut 0x4153) */
void ap_display_lut_4153_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (!g_log_shooting && is_log_isp_active(0) && payload && sz >= 5u) {
        payload[0] = 1u;
        payload[1] = 1u;
        payload[2] = 1u;
        payload[3] = 1u;
        payload[4] = 1u;
    }
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x03554164 (BL ap_uipc_trace inside Bulk4063: buf = x20 + 8, sz = 0x920) */
void ap_bulk4063_hook(u32 cmd_id, uint8_t *buf, u64 sz) {
    u32 cine = 1u;
    if (is_log_isp_active(&cine) && buf && sz >= 0x880u) {
        buf[0x8C] = 0u;                 /* 0x4010 DRO = OFF (x20 + 0x94) */
        patch_iso_slog3(buf + 0x184u);  /* 0x4029 ISO = Base 800 (x20 + 0x18C) */
        buf[0x1B4] = 0xFFu;             /* 0x402F Creative Look = OFF (x20 + 0x1BC) */
        if (buf[0x290u + 46u] == 0u)
            fill_pp_payload(buf + 0x290u, 1u, cine); /* 0x4056 PP = S-Log3 (x20 + 0x298) */
        if (!g_log_shooting) {
            buf[0x854u + 1u] = 0u;      /* 0x4151 SetLutParam apply_mode=0 (x20 + 0x85C) */
            buf[0x874u + 0u] = 1u;      /* 0x4153 SetDisplayLut out0..out4=1 (x20 + 0x87C) */
            buf[0x874u + 1u] = 1u;
            buf[0x874u + 2u] = 1u;
            buf[0x874u + 3u] = 1u;
            buf[0x874u + 4u] = 1u;
        }
        g_lut_isp_state[2] = 1u;
    } else {
        g_lut_isp_state[2] = 0u;
    }
    ap_uipc_trace(cmd_id, buf, sz);
}
