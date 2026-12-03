"""Live protocol, bounded-buffer, idle, cancellation and reconnect checks."""
import argparse
import asyncio
from datetime import datetime,timezone,timedelta
import json
from pathlib import Path
import random
import struct
import time

from ble_client import ThermoReplyBLE, DeviceError
from thermoreply import ALPHABET, MAX_QUESTION, prompt_ids


async def main(args):
    report={"started_at":datetime.now(timezone(timedelta(hours=3))).isoformat(),
            "status":"running","checks":[]}
    def save():
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    def passed(name,**data):
        report['checks'].append({'name':name,'passed':True,**data})
        save();print('PASS',name,flush=True)
    async def expect_error(device,packet,code,name):
        try:
            await device.exchange(bytes(packet))
        except DeviceError as error:
            assert error.code==code,(name,error.code,code)
            passed(name,error_code=code,request_hex=bytes(packet).hex())
        else:
            raise AssertionError(name+' was accepted')
    async def begin(device,length):
        seq=device.next_sequence()
        await device.exchange(bytes([2,seq,length]),0x82)
        return seq
    async def fill_and_run(device,tokens):
        seq=await begin(device,len(tokens))
        for offset in range(0,len(tokens),8):
            chunk=tokens[offset:offset+8]
            await device.exchange(bytes([3,seq,offset])+struct.pack("<"+"H"*len(chunk),*chunk),0x83)
        await device.exchange(bytes([4,seq]),0x84)
        return seq
    async def reconnect_checks():
        async with ThermoReplyBLE(args.address,True) as device:
            await fill_and_run(device,[5]*MAX_QUESTION)
        async with ThermoReplyBLE(args.address,True) as device:
            assert device.info['phase']==0
            result=await device.infer('items = []\nprint(items[0])')
            assert result['answer']=='accessing an empty list'
            passed('close_mid_inference_and_reconnect_with_explicit_cancel',
                   cancelled_phase=device.cancelled_phase_on_connect,result=result)
        await asyncio.sleep(5)
        async with ThermoReplyBLE(args.address,True) as device:
            result=await device.infer('items = [4]\nprint(items[0])')
            assert result['answer']=='looks fine'
            passed('unconnected_sleep_then_reconnect',result=result)
    save()
    try:
        if args.reconnect_only:
            await reconnect_checks()
            report['status']='complete'
            return
        async with ThermoReplyBLE(args.address,True) as device:
            report['device_info']=device.info
            # The expanded firmware accepts up to MAX_QUESTION (192) tokens.
            # Reject the first over-limit value and the largest one-byte value.
            for length in (0,MAX_QUESTION+1,255):
                await expect_error(device,[2,device.next_sequence(),length],3,f'reject_length_{length}')
            seq=await begin(device,2)
            await expect_error(device,[3,seq,1,5,0],4,'reject_out_of_order_offset')
            await device.cancel()
            seq=await begin(device,1)
            await expect_error(device,[3,seq,0,5,0,6,0],4,'reject_input_overflow')
            await device.cancel()
            for token in (0,1,2,3,4,len(ALPHABET),65535):
                seq=await begin(device,1)
                packed=struct.pack('<H',token)
                await expect_error(device,[3,seq,0,*packed],5,f'reject_invalid_token_{token}')
                await device.cancel()
            seq=await begin(device,2)
            await device.exchange(bytes([3,seq,0,5,0]),0x83)
            await expect_error(device,[4,seq],6,'reject_incomplete_input')
            await device.cancel()
            await begin(device,1)
            await expect_error(device,[2,device.next_sequence(),1],2,'reject_second_active_request')
            await device.cancel()
            await expect_error(device,[0xfe,device.next_sequence()],7,'reject_unknown_opcode')
            await expect_error(device,[4,device.next_sequence()],6,'reject_run_without_input')
            for count in (1,112,MAX_QUESTION):
                result=await device.infer_tokens([5]*count)
                assert len(result['answer_tokens'])<=40
                assert result.get('stack_canary_untouched_bytes',0)>=4096
                passed(f'valid_input_boundary_{count}',result=result)
            rng=random.Random(20261118)
            for index in range(20):
                size=(1,2,40,111,112,MAX_QUESTION,MAX_QUESTION-1)[index%7]
                tokens=[rng.randrange(5,len(ALPHABET)) for _ in range(size)]
                result=await device.infer_tokens(tokens)
                assert len(result['answer_tokens'])<=40
                assert result.get('stack_canary_untouched_bytes',0)>=4096
                passed(f'bounded_token_fuzz_{index}',result=result)
            await fill_and_run(device,[5]*MAX_QUESTION)
            await device.cancel()
            result=await device.infer('result = total / 0')
            assert result['answer']=='division by zero'
            passed('cancel_running_request_and_recover',result=result)
            seq=await begin(device,1)
            start=time.perf_counter()
            try:
                await device.receive(seq,timeout=35)
            except DeviceError as error:
                assert error.code==9
            else:
                raise AssertionError('Missing assembly timeout')
            passed('incomplete_input_timeout',seconds=time.perf_counter()-start)
            await asyncio.sleep(3)
            result=await device.infer('result = total / 2')
            assert result['answer']=='looks fine'
            passed('idle_then_resume',result=result)
        await reconnect_checks()
        report['status']='complete'
    except BaseException as error:
        report['status']='error';report['error']=repr(error)
        raise
    finally:
        report['finished_at']=datetime.now(timezone(timedelta(hours=3))).isoformat()
        save()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--address',required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--reconnect-only',action='store_true')
    asyncio.run(main(p.parse_args()))
