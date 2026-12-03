"""Read pvvx diagnostics/private Mi records, optionally perform validated OTA.

Only the explicit --address is used. State files omit key payloads from
transaction summaries. Private Mi keys are backed up separately.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import struct

from bleak import BleakClient, BleakScanner
from mijia_session import ROOT, TARGET, stamp, upload, validate_firmware
from windows_ble import known_client

CFG = "00001f1f-0000-1000-8000-00805f9b34fb"


async def ai_priority_probe(client, record):
    """Prepare callbacks to check AI cancellation during this actual OTA."""
    sys.path.insert(0, str(ROOT))
    from ble_client import ThermoReplyBLE, DATA_UUID, MODEL_TAG
    device = ThermoReplyBLE(TARGET)
    device.client = client
    await client.start_notify(DATA_UUID, lambda _, data: device.queue.put_nowait(bytes(data)))
    device.info = await device.get_info()
    if bytes.fromhex(device.info['model_tag']) != MODEL_TAG:
        raise RuntimeError('Unexpected model in OTA priority probe')
    record['ai_ota_priority'] = {'info_before': device.info, 'passed': False}

    async def before_start():
        await device.cancel()
        seq = device.next_sequence()
        await device.exchange(bytes([2, seq, 112]), 0x82)
        for offset in range(0, 192, 8):
            chunk=[5]*min(8,192-offset)
            await device.exchange(bytes([3, seq, offset]) + struct.pack('<'+'H'*len(chunk),*chunk), 0x83)
        await device.exchange(bytes([4, seq]), 0x84)
        info = await device.get_info()
        record['ai_ota_priority']['phase_immediately_before_ota'] = info['phase']
        if info['phase'] not in (2,3,4,5,6):
            raise RuntimeError('AI was not computing immediately before OTA')

    async def after_start():
        # The device aborts the model notification queue during OTA. The rejection
        # remains readable in the characteristic, but is not notified.
        seq = device.next_sequence()
        await client.write_gatt_char(DATA_UUID, bytes([2, seq, 1]), response=True)
        rejected = bytes(await client.read_gatt_char(DATA_UUID, use_cached=False))
        record['ai_ota_priority']['rejected_request_hex'] = rejected.hex()
        record['ai_ota_priority']['observation_method'] = 'uncached_GATT_read; OTA suppresses AI notifications'
        if len(rejected)<4 or rejected[:4] != bytes([0xe0,seq,8,0]):
            raise RuntimeError('OTA did not clear AI state and reject new work')
        record['ai_ota_priority']['passed'] = True
        await client.stop_notify(DATA_UUID)
        print('PASS OTA cancelled active AI and rejected a new request', flush=True)

    return before_start, after_start


async def main(args):
    global TARGET
    TARGET=args.address.upper()
    state=(args.state_dir or ROOT/".private"/TARGET.replace(":","-")).resolve()
    state.mkdir(parents=True,exist_ok=True)
    if args.flash:
        validate_firmware(args.flash)
    if args.verify_ai_ota_priority and not args.flash:
        raise ValueError('--verify-ai-ota-priority requires --flash')
    record = {"started_at": stamp(), "address": TARGET}
    notifications = []
    private = []
    try:
        if args.known_address:
            client=known_client(TARGET)
            record['connection_method']='known_public_MAC_uncached_GATT'
        else:
            dev = await BleakScanner.find_device_by_address(TARGET, timeout=60)
            if not dev:
                raise RuntimeError("A not advertising")
            client=BleakClient(dev, timeout=25, winrt={"use_cached_services":False})
        async with client:
            if not client.services.get_characteristic(CFG):
                raise RuntimeError("Expected pvvx command characteristic missing")
            for short, field in (("2a27","hardware"),("2a28","software"),("2a26","firmware")):
                record[field] = bytes(await client.read_gatt_char(f"0000{short}-0000-1000-8000-00805f9b34fb",use_cached=False)).decode().rstrip("\x00")
            if record["hardware"] != "B1.4":
                raise RuntimeError("A hardware mismatch")
            print('Verified A',record['hardware'],record['software'],record['firmware'],flush=True)
            def received(_, d):
                data = bytes(d)
                item = {"at":stamp(),"hex":data.hex()}
                if data and data[0] in (0x10,0x11,0x12,0x13,0x14,0x15,0x18):
                    private.append(item)
                else:
                    notifications.append(item)
            await client.start_notify(CFG,received)
            for command in (b'\x00', b'\x55', b'\x02', b'\x60', b'\x33\x01'):
                await client.write_gatt_char(CFG,command,response=True)
                await asyncio.sleep(.5)
            await asyncio.sleep(2)
            if args.backup:
                await client.write_gatt_char(CFG,b'\x15',response=True)
                await asyncio.sleep(3)
                folder=state
                folder.mkdir(parents=True,exist_ok=True)
                output=folder/f'{args.label}-mi-keys.json'
                output.write_text(json.dumps({"address":TARGET,"at":stamp(),"notifications":private},indent=2)+'\n',encoding='utf-8')
                record['private_record_count']=len(private)
                record['private_backup_file']=output.name
                print('Private Mi backup saved; payloads omitted from public log',flush=True)
            await client.stop_notify(CFG)
            record['notifications']=notifications
            for short,field,denom in (('2a6e','temperature_c',100),('2a6f','humidity_percent',100),('2a19','battery_percent',1)):
                b=bytes(await client.read_gatt_char(f'0000{short}-0000-1000-8000-00805f9b34fb',use_cached=False))
                record[field]=int.from_bytes(b,'little',signed=short=='2a6e')/denom
            print('Sensors',record['temperature_c'],record['humidity_percent'],'battery',record['battery_percent'],'%',flush=True)
            if args.flash:
                record['low_battery_override_authorized'] = args.allow_low_battery
                if record['battery_percent'] < 50 and not args.allow_low_battery:
                    raise RuntimeError('Battery below conservative 50% pvvx gate')
                if record['battery_percent'] < 50:
                    print('Explicit caller override of the conservative battery gate recorded.',flush=True)
                if args.verify_ai_ota_priority:
                    before, after = await ai_priority_probe(client, record)
                    await upload(client,args.flash,record,before_start=before,after_start=after)
                else:
                    await upload(client,args.flash,record)
            record['status']='session_finished'
    except Exception as e:
        record['status']='error'
        record['error']=repr(e)
        print('ERROR',repr(e),flush=True)
    record['finished_at']=stamp()
    path=state/'records'/f'{args.label}.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
    print('Saved',path,flush=True)
    if record['status']=='error':
        raise SystemExit(1)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--label',required=True)
    p.add_argument('--address',required=True)
    p.add_argument('--state-dir',type=Path)
    p.add_argument('--backup',action='store_true')
    p.add_argument('--flash',type=Path)
    p.add_argument('--known-address',action='store_true')
    p.add_argument('--allow-low-battery',action='store_true',help='Explicitly override the conservative 50% battery gate; authorization is recorded')
    p.add_argument('--verify-ai-ota-priority',action='store_true',
                   help='With --flash, verify active ThermoReply inference is cleared by OTA')
    asyncio.run(main(p.parse_args()))
