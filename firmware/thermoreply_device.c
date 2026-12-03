/* Cooperative inference transport for the original LYWSD03MMC MCU. */
#include "tl_common.h"
#include "stack/ble/ble.h"
#include "app.h"
#include "ble.h"
#include "lcd.h"
#include "thermoreply_device.h"
#define THERMOREPLY_SDK_TYPES 1
#include "runtime.h"
#include "thermoreply_metadata.h"

#define INPUT_LIMIT THERMOREPLY_INPUT_LIMIT
#define OUTPUT_LIMIT 40
#define END_ID 3
#define IDLE 0
#define RECEIVING 1
#define INIT 2
#define PREFILL 3
#define ANSWER 4
#define PREDICT 5
#define CONSUME 6
#define SEND 7
#define FINISH 8
#define DRAIN 9

/* CCC and the Auto flag are retained. Model state stays in ordinary SRAM and deep retention
 * is disabled while any request is active. Wake-up always resets idle state. */
RAM u16 thermoreply_ccc;
RAM u8 thermoreply_auto_screen = 1;
static u8 screen_dirty;
u8 thermoreply_value[20];
static struct {
    u32 last_activity;
    u32 started;
    u32 compute_ticks;
    u32 wall_ticks;
    u32 prefill_ticks, decode_ticks, first_token_ticks;
    u8 metrics_sent;
    u32 canary_begin;
    u32 canary_end;
    ThermoReplyWorkspace workspace;
    u16 input[INPUT_LIMIT];
    u8 output[OUTPUT_LIMIT];
    u8 phase, seq, length, received, position, written, sent, pending;
    u8 reply_length, capped;
    u16 steps;
} job;
static const u8 model_tag[8] = THERMOREPLY_MODEL_TAG;
extern u8 _end_bss_;

/* Paint only unused main-stack space, leaving 1024 bytes below the current
 * frame untouched. IRQ uses upstream's separate reserved irq_stk area.
 * This yields a conservative stack high-water upper bound, not exact SP. */
static void stack_prepare(void)
{
    volatile u8 marker;
    u32 begin = ((u32)&_end_bss_ + 15) & ~15u;
    u32 end = (u32)&marker;
    volatile u8 *p;
    job.canary_begin = begin;
    job.canary_end = begin;
    if (end < begin + 1024) return;
    end -= 1024;
    for (p = (volatile u8*)begin; (u32)p < end; ++p) *p = 0xa5;
    job.canary_end = end;
}

static u16 stack_untouched(void)
{
    volatile u8 *p = (volatile u8*)job.canary_begin;
    while ((u32)p < job.canary_end && *p == 0xa5) ++p;
    return (u32)p - job.canary_begin;
}

static void put32(u8 *p, u32 value)
{
    p[0] = value; p[1] = value >> 8; p[2] = value >> 16; p[3] = value >> 24;
}

void thermoreply_device_init(void)
{
    memset(&job, 0, sizeof(job));
    memset(thermoreply_value, 0, sizeof(thermoreply_value));
    screen_dirty = 0;
}

int thermoreply_screen_active(void)
{
    return thermoreply_auto_screen && job.phase >= RECEIVING && job.phase <= DRAIN;
}

static void screen_flush(void)
{
    if (screen_dirty) {
        screen_dirty = 0;
        lcd_flg.b.ext_data_buf = 0;
        lcd();
        update_lcd();
    }
}

void thermoreply_device_abort(void)
{
    if (thermoreply_screen_active()) screen_dirty = 1;
    memset(&job, 0, sizeof(job));
}

int thermoreply_device_busy(void)
{
    return job.phase != IDLE || job.pending || screen_dirty;
}

static void reply(u8 opcode, u8 seq, u8 code)
{
    memset(thermoreply_value, 0, 20);
    thermoreply_value[0] = opcode;
    thermoreply_value[1] = seq;
    thermoreply_value[2] = code;
    thermoreply_value[3] = job.phase;
    job.reply_length = 4;
    job.pending = 1;
}

static void info(u8 seq)
{
    reply(0x81, seq, 1);
    thermoreply_value[4] = INPUT_LIMIT;
    thermoreply_value[5] = OUTPUT_LIMIT;
    thermoreply_value[6] = THERMOREPLY_HIDDEN;
    thermoreply_value[7] = THERMOREPLY_EMBEDDING;
    memcpy(thermoreply_value + 8, model_tag, 8);
    thermoreply_value[16] = CLOCK_SYS_CLOCK_HZ / 1000000;
    thermoreply_value[17] = 0x07; /* screen control, delivery confirmation, and timing capabilities */
    thermoreply_value[18] = sizeof(ThermoReplyWorkspace) & 255;
    thermoreply_value[19] = sizeof(ThermoReplyWorkspace) >> 8;
    job.reply_length = 20;
}

int thermoreply_device_write(void *packet)
{
    rf_packet_att_data_t *request = packet;
    int len = request->l2cap - 3;
    const u8 *p = request->dat;
    u8 seq = len >= 2 ? p[1] : 0;
    if (len < 2 || len > 20) {
        reply(0xe0, seq, 1); /* malformed */
        return 0;
    }
    if (wrk.ota_is_working) {
        reply(0xe0, seq, 8); /* OTA */
        return 0;
    }
    if (p[0] == 1) {
        info(seq);
        return 0;
    }
    if (p[0] == 5) {
        thermoreply_device_abort();
        reply(0x85, seq, 0);
        return 0;
    }
    if (p[0] == 6) {
        reply(0x86, seq, job.phase);
        return 0;
    }
    if (p[0] == 8) {
        if (len != 2 || job.phase != DRAIN || seq != job.seq || job.pending) {
            reply(0xe0, seq, 6);
        } else {
            thermoreply_device_abort();
            reply(0x88, seq, 0);
        }
        return 0;
    }
    if (p[0] == 7) {
        if (len != 2 && (len != 3 || p[2] > 1)) {
            reply(0xe0, seq, 1);
        } else if (len == 3 && job.phase != IDLE) {
            reply(0xe0, seq, 2);
        } else {
            if (len == 3) {
                thermoreply_auto_screen = p[2];
                screen_dirty = 1;
            }
            reply(0x87, seq, thermoreply_auto_screen);
        }
        return 0;
    }
    if (p[0] == 2) {
        if (job.phase != IDLE) {
            reply(0xe0, seq, 2); /* busy */
        } else if (len != 3 || p[2] == 0 || p[2] > INPUT_LIMIT) {
            reply(0xe0, seq, 3); /* length */
        } else {
            thermoreply_device_abort();
            job.seq = seq;
            job.length = p[2];
            job.phase = RECEIVING;
            if (thermoreply_auto_screen) screen_dirty = 1;
            job.last_activity = clock_time();
            reply(0x82, seq, job.length);
        }
    } else if (p[0] == 3) {
        if (job.phase != RECEIVING || seq != job.seq || len < 5 ||
            ((len - 3) & 1) || p[2] != job.received ||
            job.received + (len - 3) / 2 > job.length) {
            reply(0xe0, seq, 4); /* sequence/offset */
        } else {
            u8 count = (len - 3) / 2;
            u8 i;
            for (i = 0; i < count; ++i) {
                u16 token = p[3 + 2 * i] | ((u16)p[4 + 2 * i] << 8);
                if (token >= THERMOREPLY_VOCABULARY || token < 5) {
                    thermoreply_device_abort();
                    reply(0xe0, seq, 5); /* reserved/unknown token */
                    return 0;
                }
                job.input[job.received + i] = token;
            }
            job.received += count;
            job.last_activity = clock_time();
            reply(0x83, seq, job.received);
        }
    } else if (p[0] == 4) {
        if (len != 2 || job.phase != RECEIVING || seq != job.seq ||
            job.received != job.length) {
            reply(0xe0, seq, 6); /* incomplete */
        } else {
            job.phase = INIT;
            if (thermoreply_auto_screen) screen_dirty = 1;
            job.started = job.last_activity = clock_time();
            reply(0x84, seq, 0);
        }
    } else {
        reply(0xe0, seq, 7); /* unknown command */
    }
    return 0;
}

void thermoreply_device_loop(void)
{
    u32 before;
    u8 token, phase_before;
    if (!wrk.ble_connected || wrk.ota_is_working) {
        thermoreply_device_abort();
        if (!wrk.ota_is_working) screen_flush();
        return;
    }
    screen_flush();
    if (job.phase != IDLE && clock_time_exceed(job.last_activity, 30000000)) {
        u8 seq = job.seq;
        thermoreply_device_abort();
        reply(0xe0, seq, 9); /* timeout */
    }
    if (job.pending) {
        if ((thermoreply_ccc & 1) && blc_ll_getTxFifoNumber() < 8 &&
            bls_att_pushNotifyData(ThermoReply_VALUE_H, thermoreply_value,
                                  job.reply_length) == BLE_SUCCESS) {
            job.pending = 0;
        }
        return;
    }
    before = clock_time();
    phase_before = job.phase;
    switch (job.phase) {
    case INIT:
        stack_prepare();
        before = clock_time(); /* exclude stack-probe initialization */
        thermoreply_reset(&job.workspace);
        job.phase = PREFILL;
        job.steps++;
        break;
    case PREFILL:
        thermoreply_consume(&job.workspace, job.input[job.position++]);
        job.steps++;
        if (job.position == job.length) job.phase = ANSWER;
        break;
    case ANSWER:
        thermoreply_begin_answer(&job.workspace);
        job.steps++;
        job.phase = PREDICT;
        break;
    case PREDICT:
        token = thermoreply_predict(&job.workspace);
        if (token == END_ID || job.written == OUTPUT_LIMIT) {
            job.capped = token != END_ID;
            job.wall_ticks = clock_time() - job.started;
            job.phase = SEND;
        } else {
            if (!job.written) job.first_token_ticks = clock_time() - job.started;
            job.output[job.written++] = token;
            job.phase = job.written == OUTPUT_LIMIT ? PREDICT : CONSUME;
        }
        break;
    case CONSUME:
        thermoreply_consume(&job.workspace, job.output[job.written - 1]);
        job.steps++;
        job.phase = PREDICT;
        break;
    case SEND:
        if (job.sent < job.written) {
            u8 count = job.written - job.sent;
            if (count > 16) count = 16;
            reply(0x90, job.seq, job.sent);
            thermoreply_value[3] = count;
            memcpy(thermoreply_value + 4, job.output + job.sent, count);
            job.reply_length = count + 4;
            job.sent += count;
        } else {
            job.phase = FINISH;
        }
        return;
    case FINISH:
    {
        if (!job.metrics_sent) {
            reply(0x92, job.seq, 0);
            put32(thermoreply_value + 4, job.prefill_ticks / 16);
            put32(thermoreply_value + 8, job.decode_ticks / 16);
            put32(thermoreply_value + 12, job.first_token_ticks / 16);
            job.reply_length = 16;
            job.metrics_sent = 1;
            return;
        }
        u16 untouched = stack_untouched();
        u16 painted = job.canary_end - job.canary_begin;
        u16 offset = job.canary_begin - 0x840000;
        reply(0x91, job.seq, job.written);
        thermoreply_value[3] = job.capped;
        put32(thermoreply_value + 4, job.compute_ticks / 16);
        put32(thermoreply_value + 8, job.wall_ticks / 16);
        thermoreply_value[12] = job.steps;
        thermoreply_value[13] = job.steps >> 8;
        thermoreply_value[14] = untouched;
        thermoreply_value[15] = untouched >> 8;
        thermoreply_value[16] = painted;
        thermoreply_value[17] = painted >> 8;
        thermoreply_value[18] = offset;
        thermoreply_value[19] = offset >> 8;
        job.reply_length = 20;
        job.phase = DRAIN;
        return;
    }
    case DRAIN:
        /* Remain active until host validates RESULT/DONE and acknowledges opcode 8. */
        return;
    default:
        return;
    }
    {
        u32 elapsed = clock_time() - before;
        job.compute_ticks += elapsed;
        if (phase_before <= ANSWER) job.prefill_ticks += elapsed;
        else job.decode_ticks += elapsed;
        if ((phase_before == INIT && job.phase == PREFILL) ||
            (phase_before == ANSWER && job.phase == PREDICT) ||
            (phase_before == PREDICT && job.phase == SEND))
            reply(0x93, job.seq, job.phase);
    }
}
