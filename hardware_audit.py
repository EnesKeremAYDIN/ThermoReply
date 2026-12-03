"""Real MCU raw-token parity on frozen audit samples and repeat-load requests."""
import argparse
import asyncio
from collections import defaultdict
import ctypes
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
from ble_client import ThermoReplyBLE
from thermoreply import WindowsModel, prompt_ids, MAX_ANSWER

ROOT=Path(__file__).parent

def stamp(): return datetime.now(timezone.utc).isoformat()
def sample_cases(rows,count):
    groups=defaultdict(list)
    for row in rows:groups[(row.get('family','unknown'),row['expected'])].append(row)
    rng=random.Random(20261119)
    for group in groups.values():rng.shuffle(group)
    selected=[]
    while len(selected)<count and any(groups.values()):
        for key in sorted(groups):
            if groups[key] and len(selected)<count:selected.append(groups[key].pop())
    return selected

async def main(args):
    model=WindowsModel()
    rows=json.loads(args.audit.read_text(encoding='utf-8'))
    selected=sample_cases(rows,args.count)
    if not selected or args.repeat<0: raise ValueError('Positive audit count and nonnegative repeat count required')
    repeats=[selected[i%min(10,len(selected))] for i in range(args.repeat)]
    report={'status':'running','started_at':stamp(),'method':'Seeded family/label-stratified subset of the frozen Windows audit; raw generated token comparison. Repeats validate transport determinism, not independent accuracy.',
            'audit_source_sha256':hashlib.sha256(args.audit.read_bytes()).hexdigest(),'model_header_sha256':hashlib.sha256((ROOT/'artifacts/model_int8.h').read_bytes()).hexdigest(),'results':[]}
    def save():args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    save()
    try:
        async with ThermoReplyBLE(args.address,True) as device:
            report['device_info']=device.info
            assert device.info['capabilities'] & 0x07 == 0x07
            for index,row in enumerate(selected+repeats):
                # The expanded tokenizer uses IDs above 255, so prompts must
                # cross the C boundary as uint16 values just like BLE packets.
                ids=prompt_ids(row['source']);inp=(ctypes.c_uint16*len(ids))(*ids);out=(ctypes.c_uint8*MAX_ANSWER)()
                n=model.generate(inp,len(ids),out,MAX_ANSWER);reference=list(out[:n])
                result=await device.infer(row['source'])
                assert result['answer_tokens']==reference,('token mismatch',index)
                assert result['delivery_confirmed']
                assert abs(result['device_compute_us']-result['device_prefill_us']-result['device_decode_us'])<=2
                assert result['device_decode_us']>0
                assert result['stack_canary_untouched_bytes']>=4096
                stages={p['stage'] for p in result['stages']}
                assert {'accepting','input_transfer','prefill','generating','reply_transfer','confirming','confirmed'}<=stages
                report['results'].append({'suite':'frozen_audit' if index<len(selected) else 'repeat_load','source':row['source'],'expected':row['expected'],'family':row.get('family'), 'correct':result['answer']==row['expected'],'exact_int8_token_match':True,**result})
                save()
                if (index+1)%20==0:print('PASS raw token parity',index+1,flush=True)
        unique=[x for x in report['results'] if x['suite']=='frozen_audit']
        report.update(status='complete',summary={'audit_count':len(unique),'audit_correct':sum(x['correct'] for x in unique),'raw_parity_count':len(report['results']),'repeat_count':len(report['results'])-len(unique),'all_delivery_confirmed':True,'timing_accounting_passed':True})
    except BaseException as error:
        report.update(status='error',error=repr(error));raise
    finally:report['finished_at']=stamp();save()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--address',required=True);p.add_argument('--audit',type=Path,default=ROOT/'artifacts/candidates/final-audit.json');p.add_argument('--output',type=Path,required=True)
    p.add_argument('--count',type=int,default=120);p.add_argument('--repeat',type=int,default=100)
    asyncio.run(main(p.parse_args()))
