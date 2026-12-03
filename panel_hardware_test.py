"""Exercise a running local panel API against one explicitly addressed device.

This test disconnects/reconnects, changes the LCD, cancels requests and clears
in-memory chat history. No OTA, key access or firmware write is performed.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request,urlopen,build_opener,ProxyHandler

ROOT=Path(__file__).resolve().parent


def main(args):
    url=args.url.rstrip('/')
    if urlsplit(url).hostname not in ('127.0.0.1','localhost') or urlsplit(url).scheme!='http':
        raise ValueError('Tests must target the local loopback HTTP panel')
    opener=build_opener(ProxyHandler({}))
    session=json.load(opener.open(url+'/api/session',timeout=10))
    token=session['token']
    report={'started_at':datetime.now(timezone.utc).isoformat(),'status':'running','checks':[],
            'target_address':args.address,'source_sha256':{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest()
            for f in ('web_server.py','panel_service.py','device_control.py','ble_client.py','web/app.js','web/style.css')}}
    def save():
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    def request(path,body=None,expected=200):
        headers={}
        if body is not None:
            headers={'Content-Type':'application/json','X-ThermoReply-Token':token}
        req=Request(url+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
        try:
            with opener.open(req,timeout=65) as response: status,data=response.status,json.load(response)
        except HTTPError as error:
            status,data=error.code,json.load(error)
        if status!=expected: raise AssertionError(f'{path}: expected {expected}, received {status}: {data}')
        return data
    def passed(name,**evidence):
        report['checks'].append({'name':name,'passed':True,**evidence}); save(); print('PASS',name,flush=True)
    def connect():
        state=request('/api/connect',{'address':args.address,'display':'auto','known_address':True})
        assert state['connected'] and state['address']==args.address
        return state
    def wait_running():
        until=time.monotonic()+5
        while time.monotonic()<until:
            state=request('/api/state')
            if state['can_cancel']: return state
            time.sleep(.015)
        raise AssertionError('Inference did not enter a cancellable state')
    save()
    try:
        state=request('/api/state')
        if state['connected']:
            assert state['address']==args.address,'Different device already connected'
        else: state=connect()
        assert state['details']['hardware']=='B1.4'
        assert state['details']['model_info']['clock_mhz']==48
        passed('connected_identity_and_model',details=state['details'])
        state=request('/api/refresh',{})
        assert state['details']['ota_available']
        passed('live_refresh_and_ota_presence',details=state['details'])
        for index,(code,expected) in enumerate([
            ('result = total / 0','division by zero'),('result = total / 2','looks fine'),
            ('items = []\nprint(items[0])','accessing an empty list'),
            ('items = [4]\nprint(items[0])','looks fine')]):
            result=request('/api/infer',{'code':code})
            assert result['answer']==expected and result['execution']=='device_raw'
            assert result['model_tag']==state['details']['model_info']['model_tag']
            assert result.get('delivery_confirmed')
            passed(f'real_device_reply_{index}',source=code,result=result)
        before=len(request('/api/state')['history'])
        for label,code in [('empty',''),('malformed','items = ['),('too_many_lines','a=1\nb=2\nc=3\nd=4'),
                           ('too_long','a'*1025),('unsupported_character','a = 😀')]:
            error=request('/api/infer',{'code':code},400)
            passed('reject_'+label,error=error)
        assert len(request('/api/state')['history'])==before
        for mode in ('thermometer','nines','auto'):
            state=request('/api/display',{'mode':mode})
            display=state['display']
            if mode=='thermometer': assert display['validity_seconds']==0 and not display['nines_buffer_verified']
            elif mode=='nines': assert display['nines_buffer_verified']
            else: assert display['auto_enabled'] and not display['nines_buffer_verified']
            passed('display_'+mode,display=display)
        rejected=request('/api/display',{'mode':'keep'},400)
        passed('removed_keep_option_rejected',error=rejected)
        long_code='x = '+' + '.join(['1']*50)
        with ThreadPoolExecutor(max_workers=1) as pool:
            task=pool.submit(request,'/api/infer',{'code':long_code},409)
            wait_running()
            rejected=request('/api/refresh',{},409)
            assert rejected['code']=='busy'
            passed('busy_operation_rejected',error=rejected)
            cancelled=request('/api/cancel',{})
            assert cancelled['cancelled']
            result=task.result(timeout=15)
            assert result['code']=='cancelled'
            passed('cancel_real_inference',error=result)
        result=request('/api/infer',{'code':'result = total / 0'})
        assert result['answer']=='division by zero'
        passed('inference_recovers_after_cancel',result=result)
        with ThreadPoolExecutor(max_workers=1) as pool:
            task=pool.submit(request,'/api/infer',{'code':long_code},409)
            wait_running()
            state=request('/api/disconnect',{})
            assert not state['connected']
            assert task.result(timeout=15)['code']=='cancelled'
            passed('disconnect_during_real_inference',connection=state['connection'])
        rejected=request('/api/infer',{'code':'a = 1'},409)
        assert rejected['code']=='not_connected'
        passed('inference_when_disconnected',error=rejected)
        scan=request('/api/scan',{})
        assert isinstance(scan['devices'],list)
        passed('real_bluetooth_scan',scan=scan)
        state=connect()
        assert state['display']['auto_enabled'] and not state['display']['nines_buffer_verified']
        passed('reconnect_and_reapply_auto',display=state['display'])
        for index in range(10):
            result=request('/api/infer',{'code':'result = total / '+('0' if index%2==0 else '2')})
            assert result['answer']==('division by zero' if index%2==0 else 'looks fine')
        passed('ten_repeated_real_requests',count=10,last_result=result)
        request('/api/history/clear',{})
        assert request('/api/state')['history']==[]
        passed('clear_in_memory_history')
        result=request('/api/infer',{'code':'items = []\nprint(items[0])'})
        assert result['answer']=='accessing an empty list'
        final=request('/api/refresh',{})
        assert final['connected'] and final['display']['auto_enabled'] and not final['display']['nines_buffer_verified']
        passed('final_live_state',details=final['details'],display=final['display'],last_result=result)
        report['status']='complete'
    except BaseException as error:
        report['status']='error'; report['error']=repr(error); raise
    finally:
        report['finished_at']=datetime.now(timezone.utc).isoformat(); save()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--url',default='http://127.0.0.1:8765')
    p.add_argument('--address',required=True)
    p.add_argument('--output',type=Path,required=True)
    main(p.parse_args())
