"""Explicit real-device auto-screen probe; not a unittest discovery test."""
import argparse
import asyncio
from datetime import datetime,timezone
import json
from pathlib import Path
import struct

from ble_client import ThermoReplyBLE, DATA_UUID
from device_control import DisplayControl

NINES=bytes.fromhex('60b7b710b7b7b7')


async def run(address,output):
    report={'started_at':datetime.now(timezone.utc).isoformat(),'status':'running','checks':[]}
    def passed(name,**evidence):
        report['checks'].append({'name':name,'passed':True,**evidence})
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,indent=2)+'\n')
        print('PASS',name,flush=True)
    async def start(device):
        seq=device.next_sequence()
        await device.exchange(bytes([2,seq,112]),0x82)
        for offset in range(0,112,8):
            chunk=[5]*min(8,112-offset)
            await device.exchange(bytes([3,seq,offset])+struct.pack('<'+'H'*len(chunk),*chunk),0x83)
        await device.exchange(bytes([4,seq]),0x84)
        return seq
    async def lcd(screen,nines):
        for _ in range(30):
            packet=await screen.request(b'\x60')
            if (packet==NINES)==nines: return packet.hex()
            await asyncio.sleep(.03)
        raise AssertionError('Unexpected LCD buffer '+packet.hex())
    try:
        async with ThermoReplyBLE(address,True) as device:
            report['device_info']=device.info
            assert device.info['capabilities'] & 0x07 == 0x07
            async with DisplayControl(device.client,device) as screen:
                idle=await screen.set_mode('auto')
                assert idle['auto_enabled'] and not idle['nines_buffer_verified']
                passed('auto_idle_is_thermometer',display=idle)
                seq=device.next_sequence()
                await device.exchange(bytes([2,seq,112]),0x82)
                passed('nines_during_input_reception',lcd_buffer=await lcd(screen,True))
                await device.cancel()
                seq=await start(device)
                during=await lcd(screen,True)
                passed('actual_lcd_nines_during_mcu_inference',lcd_buffer=during)
                while True:
                    packet=await device.receive(seq,expected=(0x90,0x91))
                    if packet[0]==0x91: break
                passed('nines_after_done_before_host_confirmation',lcd_buffer=await lcd(screen,True))
                await device.exchange(bytes([8,seq]),0x88)
                after=await lcd(screen,False)
                passed('normal_display_after_answer',lcd_buffer=after)
                await start(device)
                await lcd(screen,True)
                await device.cancel()
                passed('normal_display_after_cancel',lcd_buffer=await lcd(screen,False))
                await screen.set_mode('thermometer')
                await start(device)
                passed('always_thermometer_during_inference',lcd_buffer=await lcd(screen,False))
                await device.cancel()
                await screen.set_mode('nines')
                await device.infer('result = total / 0')
                passed('always_nines_after_answer',lcd_buffer=await lcd(screen,True))
                await screen.set_mode('auto')
                await start(device)
                await lcd(screen,True)
        async with ThermoReplyBLE(address,True) as device:
            async with DisplayControl(device.client,device) as screen:
                mode=await device.auto_screen()
                assert mode['enabled'] and mode['phase']==0
                passed('app_disconnect_reconnect_returns_to_normal',lcd_buffer=await lcd(screen,False),mode=mode)
        report['status']='complete'
    except BaseException as error:
        report['status']='error';report['error']=repr(error);raise
    finally:
        report['finished_at']=datetime.now(timezone.utc).isoformat()
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,indent=2)+'\n')


async def timeout_probe(address,output):
    report={'status':'running','method':'Hold RESULT notification delivery to exercise the MCU 30-second job timeout.'}
    try:
        async with ThermoReplyBLE(address,True) as device:
            async with DisplayControl(device.client,device) as screen:
                await screen.set_mode('auto')
                seq=device.next_sequence()
                await device.exchange(bytes([2,seq,112]),0x82)
                for offset in range(0,112,8):
                    chunk=[5]*min(8,112-offset)
                    await device.exchange(bytes([3,seq,offset])+struct.pack('<'+'H'*len(chunk),*chunk),0x83)
                await device.exchange(bytes([4,seq]),0x84)
                during=await screen.request(b'\x60')
                assert during==NINES
                await device.client.stop_notify(DATA_UUID)
                await asyncio.sleep(31.5)
                after=await screen.request(b'\x60')
                assert after!=NINES
                report.update(status='complete',nines_during_active_job=during.hex(),
                              normal_after_timeout=after.hex(),wait_seconds=31.5)
        async with ThermoReplyBLE(address,True) as device:
            reply=await device.infer('result = total / 0')
            assert reply['answer']=='division by zero'
            report['inference_after_reconnect']=reply
        print('PASS automatic LCD returns to normal after pending-job timeout',flush=True)
    except BaseException as error:
        report.update(status='error',error=repr(error));raise
    finally:
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--address',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--timeout-only',action='store_true')
    args=parser.parse_args()
    asyncio.run((timeout_probe if args.timeout_only else run)(args.address,args.output))
