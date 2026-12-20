/* Generated for histlvl_s3_v1. Do not edit. */
#define DESIGN_NAME "histlvl_s3_v1"
#define GUARD_COUNT 3U
#define WRITE_COUNT 2U
struct patch_guard { unsigned int addr; unsigned int len; const unsigned char *bytes; };
struct patch_write { unsigned int addr; unsigned int len; const unsigned char *old_bytes; const unsigned char *new_bytes; };
static const unsigned char g_0[16] = { 0x7f, 0x45, 0x4c, 0x46, 0x02, 0x01, 0x01, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 };
static const unsigned char g_1[5] = { 0x00, 0x00, 0x01, 0x00, 0x01 };
static const unsigned char g_2[8] = { 0x00, 0x00, 0x01, 0x00, 0x01, 0x01, 0x01, 0x01 };
static const unsigned char w_old_0[1] = { 0x00 };
static const unsigned char w_new_0[1] = { 0x01 };
static const unsigned char w_old_1[1] = { 0x00 };
static const unsigned char w_new_1[1] = { 0x01 };
static const struct patch_guard patch_guards[GUARD_COUNT] = {
    { 0x00000000U, 16U, g_0 },
    { 0x04267ad6U, 5U, g_1 },
    { 0x0426eb90U, 8U, g_2 },
};
static const struct patch_write patch_writes[WRITE_COUNT] = {
    { 0x04267ad9U, 1U, w_old_0, w_new_0 },
    { 0x0426eb93U, 1U, w_old_1, w_new_1 },
};
