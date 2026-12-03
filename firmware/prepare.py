"""Apply the small ThermoReply integration to a pinned pvvx source checkout.

The SDK stays upstream. This script copies only our inference/transport code
and inserts explicit hooks into the original sensor and BLE main loop.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import uuid

ROOT = Path(__file__).resolve().parents[1]
SERVICE = "c7b1d100-3e04-4c5c-9d40-8048f62c26b0"
DATA = "c7b1d101-3e04-4c5c-9d40-8048f62c26b0"


def replace(path, old, new):
    text = path.read_text(encoding="utf-8")
    if new in text:
        return
    if text.count(old) != 1:
        raise RuntimeError(f"Source anchor mismatch in {path}: {old[:80]!r}")
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def cbytes(value):
    return ",".join(f"0x{b:02x}" for b in uuid.UUID(value).bytes[::-1])


def prepare(upstream):
    src = upstream / "src"
    for name in ("thermoreply_device.c", "thermoreply_device.h"):
        shutil.copyfile(ROOT / "firmware" / name, src / name)
    shutil.copyfile(ROOT / "runtime.c", src / "thermoreply_runtime.c")
    shutil.copyfile(ROOT / "runtime.h", src / "runtime.h")
    (src / "artifacts").mkdir(exist_ok=True)
    model_header=ROOT / "artifacts/model_int8.h"
    shutil.copyfile(model_header, src / "artifacts/model_int8.h")
    header_text=model_header.read_text(encoding="ascii")
    vocabulary=int(re.search(r"#define VOCABULARY (\d+)",header_text)[1])
    max_question=int(re.search(r"#define MAX_QUESTION (\d+)",header_text)[1])
    digest = hashlib.sha256(model_header.read_bytes()).digest()
    (src/"thermoreply_metadata.h").write_text(
        "#define THERMOREPLY_MODEL_TAG {"+",".join(f"0x{x:02x}" for x in digest[:8])+"}\n"
        f"#define THERMOREPLY_VOCABULARY {vocabulary}\n"
        f"#define THERMOREPLY_INPUT_LIMIT {max_question}\n",
        encoding="ascii")
    include = '#include "thermoreply_device.h"\n'
    for name in ("app.c", "ble.c", "app_att.c", "lcd.c"):
        replace(src/name, '#include "ble.h"\n', '#include "ble.h"\n'+include)
    replace(src/"app.c", 'void user_init_normal(void) {//this will get executed one time after power up',
            'void user_init_normal(void) {//this will get executed one time after power up\n\tthermoreply_device_init();')
    # Initialize ordinary SRAM after the SDK has restored the MCU/BLE state.
    app_text = (src/"app.c").read_text(encoding="utf-8")
    app_text = app_text.replace(
        'void user_init_deepRetn(void) {//after sleep this will get executed\n\tthermoreply_device_init();',
        'void user_init_deepRetn(void) {//after sleep this will get executed')
    (src/"app.c").write_text(app_text,encoding="utf-8",newline="\n")
    replace(src/"app.c", '\tblc_ll_recoverDeepRetention();\n',
            '\tblc_ll_recoverDeepRetention();\n\tthermoreply_device_init();\n')
    replace(src/"app.c", '\tblt_sdk_main_loop();\n', '\tblt_sdk_main_loop();\n\tthermoreply_device_loop();\n')
    replace(src/"app.c", '\t\t\t\tSUSPEND_ADV | DEEPSLEEP_RETENTION_ADV | SUSPEND_CONN | DEEPSLEEP_RETENTION_CONN);',
            '\t\t\t\tSUSPEND_ADV | DEEPSLEEP_RETENTION_ADV | SUSPEND_CONN | DEEPSLEEP_RETENTION_CONN);\n'
            '\t\tif (thermoreply_device_busy()) bls_pm_setSuspendMask(SUSPEND_DISABLE);')
    replace(src/"ble.c", 'void app_enter_ota_mode(void) {',
            'void app_enter_ota_mode(void) {\n\tthermoreply_device_abort();')
    replace(src/"ble.c", 'void ble_disconnect_callback(u8 e, u8 *p, int n) {',
            'void ble_disconnect_callback(u8 e, u8 *p, int n) {\n\tthermoreply_device_abort();\n\tthermoreply_ccc = 0;')
    replace(src/"ble.h", '\tATT_END_H',
            '\tThermoReply_SERVICE_H,\n\tThermoReply_DECL_H,\n\tThermoReply_VALUE_H,\n\tThermoReply_CCC_H,\n\n\tATT_END_H')
    att_path=src/"app_att.c"
    att_text=att_path.read_text(encoding="utf-8")
    att_text=re.sub(r'"ThermoReply/[0-9]+\.[0-9]+\.[0-9]+"',
                    '"ThermoReply"',att_text)
    att_text=re.sub(r'static const u8 my_FirmStr\[\] = \{[^}]*\};',
                    'static const u8 my_FirmStr[] = {"ThermoReply"};',att_text)
    att_path.write_text(att_text,encoding="utf-8",newline="\n")
    replace(src/"lcd.c", '\tbool set_small_number_and_bat = true;',
            '\tif (thermoreply_screen_active()) {\n'
            '\t\tshow_temp_symbol(0);\n\t\tshow_battery_symbol(0);\n\t\tshow_smiley(0);\n'
            '\t\tshow_big_number_x10(9990);\n\t\tshow_small_number(99, 0);\n'
            '\t\tshow_ble_symbol(wrk.ble_connected != 0);\n\t\treturn;\n\t}\n'
            '\tbool set_small_number_and_bat = true;')
    definitions = (
        '/* ThermoReply 128-bit bidirectional inference characteristic. */\n'
        f'static const u8 tr_service_uuid[16] = {{{cbytes(SERVICE)}}};\n'
        f'static const u8 tr_data_uuid[16] = {{{cbytes(DATA)}}};\n'
        'static const u8 tr_declaration[19] = {CHAR_PROP_READ | CHAR_PROP_WRITE | CHAR_PROP_WRITE_WITHOUT_RSP | CHAR_PROP_NOTIFY,\n'
        ' U16_LO(ThermoReply_VALUE_H), U16_HI(ThermoReply_VALUE_H),'+cbytes(DATA)+'};\n\n')
    att_path=src/"app_att.c"
    att_text=att_path.read_text(encoding="utf-8")
    if "tr_service_uuid" not in att_text:
        replace(att_path, "// MI 0x95FE\n", definitions+"// MI 0x95FE\n")
    else:
        att_text=re.sub(r"static const u8 tr_declaration\[19\] = \{[^\n]+\n[^\n]+\};",
                        lambda m: m.group(0).replace("CHAR_PROP_WRITE | CHAR_PROP_NOTIFY",
                                                    "CHAR_PROP_WRITE | CHAR_PROP_WRITE_WITHOUT_RSP | CHAR_PROP_NOTIFY"),
                        att_text, count=1)
        att_path.write_text(att_text,encoding="utf-8",newline="\n")
    service = (
        '\t/* ThermoReply appended after all upstream handles. */\n'
        '\t{4,ATT_PERMISSIONS_READ,2,16,(u8*)&my_primaryServiceUUID,(u8*)tr_service_uuid,0},\n'
        '\t{0,ATT_PERMISSIONS_READ,2,sizeof(tr_declaration),(u8*)&my_characterUUID,(u8*)tr_declaration,0},\n'
        '\t{0,ATT_PERMISSIONS_RDWR,16,20,(u8*)tr_data_uuid,thermoreply_value,&thermoreply_device_write,0},\n'
        '\t{0,ATT_PERMISSIONS_RDWR,2,2,(u8*)&clientCharacterCfgUUID,(u8*)&thermoreply_ccc,0},\n')
    replace(src/"app_att.c", '};\n\nvoid my_att_init(void)', service+'};\n\nvoid my_att_init(void)')
    replace(src/"project.mk", 'OBJS += \\\n',
            'OBJS += \\\n$(OUT_PATH)/src/thermoreply_device.o \\\n$(OUT_PATH)/src/thermoreply_runtime.o \\\n')
    replace(src/"app_config.h", '#define CLOCK_SYS_CLOCK_HZ  \t24000000 // 16000000, 24000000, 32000000, 48000000',
            '#ifndef THERMOREPLY_CLOCK_HZ\n#define THERMOREPLY_CLOCK_HZ 24000000\n#endif\n'
            '#define CLOCK_SYS_CLOCK_HZ THERMOREPLY_CLOCK_HZ')
    config_path = src / "app_config.h"
    config = config_path.read_text(encoding="utf-8")
    start = config.index('#elif DEVICE_TYPE == DEVICE_LYWSD03MMC\n')
    end = config.index('#elif DEVICE_TYPE == DEVICE_CGDK2\n', start)
    board = config[start:end]
    if 'ThermoReply: omit unused GPIO' not in board:
        for feature in ('SERVICE_RDS', 'SERVICE_TH_TRG', 'SERVICE_SCANTIM'):
            line = next(line for line in board.splitlines(keepends=True)
                        if '| '+feature+' ' in line)
            board = board.replace(line, '', 1)
        board = board.replace('#define DEV_SERVICES',
                              '// ThermoReply: omit unused GPIO trigger/reed and central scanning.\n#define DEV_SERVICES',1)
        config_path.write_text(config[:start]+board+config[end:],encoding="utf-8",newline="\n")
    result = {"application":"ThermoReply","service_uuid":SERVICE,"data_uuid":DATA,
              "model_header_sha256":digest.hex(),"model_tag":digest[:8].hex()}
    (ROOT/"firmware/integration.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream",type=Path)
    prepare(parser.parse_args().upstream.resolve())
