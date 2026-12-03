"""Connection ownership, cancellation and loopback HTTP boundary checks."""
import asyncio
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import unittest

from panel_service import PanelService, PanelError
from web_server import PanelHTTPServer
from device_control import read_sensors, XIAOMI_LYWSD_DATA_UUID


class FakeBLE:
    def __init__(self,*_):
        self.client=self
        self.is_connected=False
        self.cancel_count=0
        self.entered=asyncio.Event()
        self.release=asyncio.Event()
        self.block=False
        self.ai_available=True; self.model_match=True
        self.expected_model_tag=None
    async def __aenter__(self): self.is_connected=True; return self
    async def __aexit__(self,*_): self.is_connected=False
    async def infer(self,source):
        self.entered.set()
        if self.block: await self.release.wait()
        return {'answer':'division by zero','answer_tokens':[1], 'device_compute_us':123,
                'ble_total_ms':20,'execution':'device_raw','input_tokens':[5]}
    async def cancel(self): self.cancel_count+=1


class FakeDisplay:
    def __init__(self,client,device=None): self.client=client
    async def __aenter__(self): return self
    async def __aexit__(self,*_): pass
    async def set_mode(self,mode): return {'mode':mode,'auto_enabled':mode=='auto','nines_buffer_verified':mode=='nines'}


async def fake_details(device):
    return {'model':'LYWSD03MMC','firmware':'ThermoReply','name':'Test device','hardware':'B1.4',
            'ai_status':'ready','model_info':{'model_tag':'test','phase':0}}


class PanelServiceTest(unittest.IsolatedAsyncioTestCase):
    def make_service(self,**kwargs):
        return PanelService(client_factory=FakeBLE,details_reader=fake_details,display_factory=FakeDisplay,**kwargs)
    async def connect(self,service): return await service.connect('AA:BB:CC:DD:EE:FF')

    async def test_model_metadata_uses_output_vocabulary(self):
        service=self.make_service()
        model,_,_=service.metadata()
        self.assertEqual(model['parameters'],39567)
        self.assertEqual(model['fixed_data_bytes'],41404)
        self.assertEqual(model['activation_table_bytes'],514)

    async def test_protocol_failure_cancels_mcu_before_next_request(self):
        service=self.make_service(); await self.connect(service)
        async def broken(source): raise RuntimeError('Malformed DONE length mismatch')
        service.device.infer=broken
        with self.assertRaises(PanelError): await service.infer('a = 1')
        self.assertEqual(service.device.cancel_count,1)
        self.assertEqual(service.session['failed'],1)
        self.assertEqual(service.progress['stage'],'failed')
        self.assertIsNone(service.active_inference)

    async def test_three_modes_and_legacy_keep_preference(self):
        with tempfile.TemporaryDirectory() as folder:
            settings=Path(folder)/'settings.json'
            settings.write_text(json.dumps({'schema':3,'display':'keep'}))
            service=self.make_service(settings_file=settings)
            self.assertEqual(service.preferred_display,'auto')
            with self.assertRaises(PanelError): await service.set_display('keep')
            with self.assertRaises(PanelError): await service.connect('AA:BB:CC:DD:EE:FF','keep')

    async def test_session_percentile_and_observation_provenance(self):
        service=self.make_service(); await self.connect(service)
        service.latencies=list(range(1,21))
        state=await service.snapshot()
        self.assertEqual(state['session']['latency_p95_ms'],19)
        self.assertEqual(state['session']['connections'],1)
        self.assertEqual(len(state['telemetry_history']),1)
        self.assertIn('weight_precision',state['model'])
        self.assertNotIn('free_ram_percent',state['memory'])
        await service.disconnect(); await service.disconnect()
        self.assertEqual(service.session['disconnects'],1)

    async def test_disconnected_inference_is_rejected(self):
        with self.assertRaises(PanelError) as error: await self.make_service().infer('a = 1')
        self.assertEqual(error.exception.code,'not_connected')

    async def test_connect_and_screen_identity(self):
        service=self.make_service(); state=await self.connect(service)
        self.assertTrue(state['connected']); self.assertEqual(state['display']['mode'],'keep')
        with self.assertRaises(PanelError): await self.connect(service)
        state=await service.disconnect(); self.assertFalse(state['connected'])

    async def test_invalid_connection_is_rejected_before_ble(self):
        service=self.make_service()
        for address in (None,123,'wrong','AA:BB:CC:DD:EE:FF/other'):
            with self.assertRaises(PanelError): await service.connect(address)
        self.assertIsNone(service.device)

    async def test_invalid_input_is_rejected_before_inference(self):
        service=self.make_service(); await self.connect(service)
        for code in ('',' \n ',123,'x'*1025,'a=1\nb=2\nc=3\nd=4','a = [','a = 😀'):
            with self.assertRaises(PanelError): await service.infer(code)
        self.assertFalse(service.device.entered.is_set())

    async def test_busy_request_does_not_interleave_gatt(self):
        service=self.make_service(); await self.connect(service)
        service.device.block=True
        task=asyncio.create_task(service.infer('a = 1'))
        await service.device.entered.wait()
        with self.assertRaises(PanelError) as error: await service.refresh()
        self.assertEqual(error.exception.code,'busy')
        self.assertTrue((await service.snapshot())['can_cancel'])
        await service.cancel()
        with self.assertRaises(PanelError) as error: await task
        self.assertEqual(error.exception.code,'cancelled')
        self.assertEqual(service.device.cancel_count,1)
        self.assertIsNone(service.operation)

    async def test_disconnect_cancels_an_inflight_request(self):
        service=self.make_service(); await self.connect(service)
        original=service.device; original.block=True
        task=asyncio.create_task(service.infer('a = 1'))
        await original.entered.wait()
        state=await service.disconnect()
        with self.assertRaises(PanelError): await task
        self.assertFalse(state['connected']); self.assertFalse(original.is_connected)
        await self.connect(service)
        self.assertEqual((await service.infer('a = 1'))['execution'],'device_raw')

    async def test_lost_link_is_not_reported_as_connected(self):
        service=self.make_service(); await self.connect(service)
        service.device.is_connected=False
        state=await service.snapshot()
        self.assertFalse(state['connected']); self.assertEqual(state['connection'],'connection_lost')

    async def test_stock_device_connects_read_only(self):
        captured=[]
        def factory(*args):
            captured.append(FakeBLE());captured[-1].ai_available=False;captured[-1].model_match=False;return captured[-1]
        async def wrong_details(_): return {'model':'Other','firmware':'Other'}
        service=PanelService(client_factory=factory,details_reader=wrong_details,display_factory=FakeDisplay)
        state=await self.connect(service)
        self.assertTrue(state['connected']);self.assertEqual(state['details']['model'],'Other')
        self.assertFalse(state['display']);self.assertFalse(captured[0].ai_available)
        await service.disconnect()

    async def test_registry_save_switch_and_remove(self):
        with tempfile.TemporaryDirectory() as folder:
            service=self.make_service(settings_file=Path(folder)/'settings.json')
            await self.connect(service)
            state=await service.save_current_device('A')
            self.assertEqual(len(state['devices']),1)
            ident=state['devices'][0]['id']
            self.assertEqual(state['devices'][0]['alias'],'A')
            with self.assertRaises(PanelError): await service.forget_device(ident)
            await service.disconnect()
            state=await service.forget_device(ident)
            self.assertEqual(state['devices'],[])

    async def test_saved_device_switches_connection_with_one_call(self):
        with tempfile.TemporaryDirectory() as folder:
            service=self.make_service(settings_file=Path(folder)/'settings.json')
            await service.connect('AA:BB:CC:DD:EE:01');a=await service.save_current_device('A');a_id=a['devices'][0]['id']
            await service.disconnect()
            await service.connect('AA:BB:CC:DD:EE:02');b=await service.save_current_device('B');b_id=next(x['id'] for x in b['devices'] if x['alias']=='B')
            switched=await service.switch_device(a_id)
            self.assertEqual(switched['address'],'AA:BB:CC:DD:EE:01')
            self.assertTrue(next(x for x in switched['devices'] if x['id']==a_id)['is_connected'])
            self.assertFalse(next(x for x in switched['devices'] if x['id']==b_id)['is_connected'])
            await service.disconnect()

    async def test_stock_xiaomi_sensor_value_uses_read_only_characteristic(self):
        class Services:
            def get_characteristic(self,uuid): return uuid in (XIAOMI_LYWSD_DATA_UUID,'00002a19-0000-1000-8000-00805f9b34fb')
        class Client:
            services=Services()
            async def read_gatt_char(self,uuid,use_cached=False):
                if uuid==XIAOMI_LYWSD_DATA_UUID:return bytes.fromhex('350c3c8c0c')
                return bytes([99])
            async def write_gatt_char(self,*args,**kwargs): raise AssertionError('sensor read must not write')
        class Device: client=Client()
        result=await read_sensors(Device())
        self.assertEqual(result['temperature_c'],31.25)
        self.assertEqual(result['humidity_percent'],60.0)
        self.assertEqual(result['battery_mv'],3212)
        self.assertEqual(result['battery_percent'],99)

    async def test_non_ai_inference_is_rejected(self):
        def factory(*args):
            device=FakeBLE();device.ai_available=False;device.model_match=False;return device
        async def stock_details(_): return {'model':'LYWSD03MMC','firmware':'1.0.0_0130','ai_status':'not_installed'}
        service=PanelService(client_factory=factory,details_reader=stock_details,display_factory=FakeDisplay)
        await self.connect(service)
        with self.assertRaises(PanelError) as error: await service.infer('a = 1')
        self.assertEqual(error.exception.code,'ai_unavailable')
        await service.disconnect()

    async def test_display_does_not_use_model_inference(self):
        service=self.make_service(); await self.connect(service)
        state=await service.set_display('thermometer')
        self.assertEqual(state['display']['mode'],'thermometer')
        self.assertFalse(service.device.entered.is_set())
        with self.assertRaises(PanelError): await service.set_display('unknown')

    async def test_history_uses_raw_device_result_and_can_clear(self):
        service=self.make_service(); await self.connect(service)
        await service.infer('total = 10 / 0')
        state=await service.snapshot()
        self.assertEqual(state['history'][0]['answer'],'division by zero')
        self.assertEqual(state['history'][0]['execution'],'device_raw')
        await service.clear_history(); self.assertEqual((await service.snapshot())['history'],[])

    async def test_scheduled_read_uses_actual_success_time(self):
        clock=[100.0]; reads=[]
        async def sensor(_):
            reads.append(clock[0]); return {'temperature_c':21.25,'updated_at':'actual-read'}
        service=self.make_service(clock=lambda:clock[0],sensor_reader=sensor)
        await self.connect(service)
        clock[0]=159; self.assertFalse(await service.refresh_if_due())
        clock[0]=160; self.assertTrue(await service.refresh_if_due())
        self.assertEqual(reads,[160])
        self.assertEqual((await service.snapshot())['freshness']['age_seconds'],0)
        self.assertEqual(service.details['updated_at'],'actual-read')

    async def test_failed_read_becomes_stale_and_retries_are_bounded(self):
        clock=[0.0];reads=[]
        async def failure(_): reads.append(clock[0]); raise OSError('Radio unavailable')
        service=self.make_service(clock=lambda:clock[0],sensor_reader=failure)
        await self.connect(service)
        clock[0]=60;self.assertFalse(await service.refresh_if_due())
        clock[0]=61;self.assertFalse(await service.refresh_if_due())
        self.assertEqual(reads,[60])
        clock[0]=301
        self.assertTrue((await service.snapshot())['freshness']['stale'])

    async def test_background_read_skips_inference_and_catches_up(self):
        clock=[0.0];reads=[]
        async def sensor(_): reads.append(1);return {'temperature_c':20}
        service=self.make_service(clock=lambda:clock[0],sensor_reader=sensor)
        await self.connect(service)
        async with service.exclusive('running inference'):
            clock[0]=65;self.assertFalse(await service.refresh_if_due())
        self.assertTrue(await service.refresh_if_due())
        self.assertEqual(reads,[1])

    async def test_metadata_refresh_and_saved_default_migration(self):
        clock=[0.0];metadata=[]
        async def details(d): metadata.append(clock[0]);return await fake_details(d)
        service=self.make_service(clock=lambda:clock[0])
        service.reader=details
        await self.connect(service)
        clock[0]=301;self.assertTrue(await service.refresh_if_due())
        self.assertEqual(metadata,[0,301])
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'settings.json';p.write_text(json.dumps({'display':'nines'}))
            s=self.make_service(settings_file=p);self.assertEqual(s.preferred_display,'auto')
            s.preferred_display='thermometer';s.save_settings()
            self.assertEqual(self.make_service(settings_file=p).preferred_display,'thermometer')


class FakeWorker:
    def __init__(self): self.calls=[]
    def call(self,name,*args):
        self.calls.append((name,args))
        if name=='infer': raise PanelError('Connect first.',409,'not_connected')
        return {'connection':'disconnected','connected':False}


class PanelHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.worker=FakeWorker(); cls.server=PanelHTTPServer(0,cls.worker)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True); cls.thread.start()
        cls.port=cls.server.server_address[1]
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(3)
    def request(self,path='/',method='GET',body=None,headers=None):
        connection=HTTPConnection('127.0.0.1',self.port,timeout=5)
        connection.request(method,path,body=body,headers=headers or {})
        response=connection.getresponse(); data=response.read(); result=(response.status,dict(response.getheaders()),data)
        connection.close(); return result
    def post_headers(self): return {'Content-Type':'application/json','X-ThermoReply-Token':self.server.token}

    def test_page_has_valid_http_and_local_assets(self):
        status,headers,data=self.request()
        self.assertEqual(status,200); self.assertIn(b'ThermoReply',data)
        self.assertIn("frame-ancestors 'none'",headers['Content-Security-Policy'])
        for path in ('/app.js','/style.css','/favicon.svg'): self.assertEqual(self.request(path)[0],200)

    def test_navigation_from_another_site_can_open_the_panel(self):
        self.assertEqual(self.request(headers={'Sec-Fetch-Site':'cross-site'})[0],200)
        self.assertEqual(self.request('/api/state',headers={'Sec-Fetch-Site':'cross-site'})[0],403)

    def test_no_arbitrary_file_access(self):
        for path in ('/../panel_service.py','/.private/panel-settings.json','/web_server.py'):
            self.assertEqual(self.request(path)[0],404)

    def test_session_and_state(self):
        status,_,raw=self.request('/api/session'); self.assertEqual(status,200)
        data=json.loads(raw); self.assertEqual(data['token'],self.server.token)
        self.assertEqual(self.request('/api/state')[0],200)

    def test_bad_host_and_origin_are_rejected(self):
        self.assertEqual(self.request('/api/state',headers={'Host':'attacker.example'})[0],403)
        self.assertEqual(self.request('/api/state',headers={'Origin':'https://attacker.example'})[0],403)

    def test_mutations_require_session_and_json(self):
        self.assertEqual(self.request('/api/connect','POST','{}',{'Content-Type':'application/json'})[0],403)
        self.assertEqual(self.request('/api/connect','POST','{}',{'X-ThermoReply-Token':self.server.token})[0],415)
        for body in ('[1]','not-json'):
            self.assertEqual(self.request('/api/connect','POST',body,self.post_headers())[0],400)
        self.assertEqual(self.request('/api/connect','POST','x'*16385,self.post_headers())[0],413)

    def test_routes_and_device_errors(self):
        self.assertEqual(self.request('/api/connect','POST',json.dumps({'address':'AA:BB:CC:DD:EE:FF'}),self.post_headers())[0],200)
        self.assertEqual(self.request('/api/infer','POST',json.dumps({'code':'a = 1'}),self.post_headers())[0],409)
        self.assertEqual(self.request('/api/flash','POST','{}',self.post_headers())[0],404)


if __name__=='__main__': unittest.main()
