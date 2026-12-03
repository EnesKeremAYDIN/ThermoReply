"""Single-owner asynchronous BLE service for the local web panel."""
import asyncio
from collections import deque
from contextlib import asynccontextmanager
import json
import hashlib
import statistics
import math
from pathlib import Path
import re
import time
import tokenize

from bleak import BleakScanner
from ble_client import ThermoReplyBLE, DATA_UUID
from device_control import DisplayControl, read_details, read_sensors, now
from thermoreply import ALPHABET, OUTPUT_ALPHABET, prompt_ids, MAX_QUESTION, MAX_SOURCE, MAX_LINES
from device_registry import DeviceRegistry


class PanelError(Exception):
    def __init__(self, message, status=400, code='invalid_request'):
        super().__init__(message)
        self.status, self.code = status, code


class PanelService:
    def __init__(self, address=None, settings_file=None, client_factory=ThermoReplyBLE,
                 details_reader=read_details, display_factory=DisplayControl, scanner=None,
                 model_header=None,
                 sensor_reader=read_sensors, clock=time.monotonic, refresh_seconds=60, identity_seconds=300):
        self.factory, self.reader, self.display_factory = client_factory, details_reader, display_factory
        self.model_header = Path(model_header).resolve() if model_header else Path(__file__).parent / 'artifacts/model_int8.h'
        self.expected_model_tag = hashlib.sha256(self.model_header.read_bytes()).digest()[:8]
        self.scanner = scanner or BleakScanner.discover
        self.settings_file = settings_file
        registry_path = (Path(settings_file).parent / 'devices.sqlite3') if settings_file else Path(__file__).parent / '.private/devices.sqlite3'
        self.registry = DeviceRegistry(registry_path)
        self.active_registry_id = None
        self.active_connection_id = None
        self.last_rssi = None
        self.preferred_display = 'auto'
        self.sensor_reader,self.clock=sensor_reader,clock
        self.refresh_seconds,self.identity_seconds=refresh_seconds,identity_seconds
        self.last_sensor_read=self.last_identity_read=None
        self.last_refresh_attempt=None
        self.suggested_address = address or ''
        if settings_file and settings_file.exists():
            try:
                saved = json.loads(settings_file.read_text(encoding='utf-8'))
                self.suggested_address = address or saved.get('address','')
                self.preferred_display = saved.get('display','auto') if saved.get('schema',2)>=3 else 'auto'
                if self.preferred_display not in ('auto','nines','thermometer'): self.preferred_display='auto'
            except (OSError,ValueError): pass
        self.device = None
        self.lock = asyncio.Lock()
        self.operation = None
        self.connection = 'disconnected'
        self.details, self.display = {}, {}
        self.address = None
        self.connecting_address = None
        self.failed_address = None
        self.connected_at = None
        self.last_error = None
        self.active_inference = None
        self.history = deque(maxlen=50)
        self.events = deque(maxlen=80)
        self.counter = 0
        self.started = time.monotonic()
        self.progress={"stage":"idle"}
        self.telemetry_history=deque(maxlen=360)
        self.session={"submitted":0,"completed":0,"cancelled":0,"failed":0,"connections":0,"disconnects":0}
        self.diagnostics={"last_successful_read":None,"last_failed_read":None,"last_read_error":None}
        self.latencies=[]
        self.event('info','Local panel ready. Device connections are read-only unless an explicit device control is used.')

    def event(self, level, message):
        self.counter += 1
        self.events.append({'id':self.counter,'at':now(),'level':level,'message':message})

    def save_settings(self):
        if self.settings_file:
            self.settings_file.parent.mkdir(parents=True,exist_ok=True)
            self.settings_file.write_text(json.dumps({'schema':3,'address':self.suggested_address,
                                                       'display':self.preferred_display},indent=2)+'\n',encoding='utf-8')

    @property
    def connected(self):
        return bool(self.device and self.device.client and self.device.client.is_connected)

    def require_device(self):
        if not self.connected:
            raise PanelError('Connect the thermometer first.',409,'not_connected')
        return self.device

    @asynccontextmanager
    async def exclusive(self, name):
        if self.lock.locked():
            raise PanelError(f'The device is {self.operation}. Wait or cancel the active request.',409,'busy')
        async with self.lock:
            self.operation = name
            try:
                yield
            except PanelError:
                raise
            except Exception as error:
                self.last_error = str(error) or type(error).__name__
                if name in ('updating readings','refreshing'):
                    self.diagnostics.update(last_failed_read=now(),last_read_error=self.last_error)
                self.event('error',f'{name}: {self.last_error}')
                raise PanelError(self.last_error,502,'device_error') from error
            finally:
                self.operation = None

    def record_read(self):
        row={k:self.details.get(k) for k in ('updated_at','temperature_c','humidity_percent','battery_percent')}
        self.telemetry_history.append(row)
        self.diagnostics['last_successful_read']=row['updated_at']

    def metadata(self):
        root=Path(__file__).parent
        header=self.model_header.read_text(encoding='utf-8')
        def constant(name,default):
            match=re.search(r'^#define '+name+r' (\d+)',header,re.M)
            return int(match[1]) if match else default
        h,e,v,ov=(constant('HIDDEN',48),constant('EMBEDDING',16),
                  constant('VOCABULARY',len(ALPHABET)),
                  constant('OUTPUT_VOCABULARY',len(OUTPUT_ALPHABET)))
        model={'parameters':v*e+3*h*e+3*h*h+6*h+ov*h+ov,
               'fixed_data_bytes':v*e+3*h*e+3*h*h+ov*h+4*(6*h+ov)+16,
               'activation_table_bytes':257*2,
               'workspace_bytes':4*h+2*e,'hidden':h,'embedding':e,'vocabulary':v,'layers':1,'architecture':'GRU',
               'weight_precision':'INT8','activation_precision':'INT16 Q12','task':'Python diagnostics','response_language':'English',
               'max_source_tokens':constant('MAX_QUESTION',144),'max_answer_tokens':constant('MAX_ANSWER',40),
               'answers':['division by zero','accessing an empty list','index out of range','looks fine','not sure']}
        memory={}
        digest=hashlib.sha256(self.model_header.read_bytes()).hexdigest()
        manifest_dirs=[root/'artifacts/firmware',self.model_header.parent/'firmware']
        manifest_paths=[]
        for directory in manifest_dirs:
            manifest_paths.extend(directory.glob('*.manifest.json'))
        for path in sorted(set(manifest_paths),key=lambda item:str(item),reverse=True):
            item=json.loads(path.read_text(encoding='utf-8'))
            if item.get('model_header_sha256')==digest and (not self.details.get('firmware') or item.get('firmware')==self.details.get('firmware')):
                memory={k:item.get(k) for k in ('bytes','static_sram_bytes','retention_and_cache_bytes','sha256')}
                memory.update(input_buffer_bytes=model['max_source_tokens'],output_buffer_bytes=model['max_answer_tokens'],source='build_manifest',physical_sram_status='Manufacturer 32 KB / board documentation 64 KiB discrepancy unresolved; no free-RAM percentage claimed.')
                memory['sram_note']=memory['physical_sram_status']
                break
        model['model_tag']=digest[:16]
        model['device_match']=None if not self.details.get('model_info') else self.details['model_info'].get('model_tag')==digest[:16]
        evaluation={}
        ep=root/'artifacts/model-evaluation.json'
        if ep.exists(): evaluation=json.loads(ep.read_text(encoding='utf-8'))
        return model,memory,evaluation

    async def snapshot(self):
        connected = self.connected
        state = self.connection
        if state=='connected' and not connected: state='connection_lost'
        last_device=self.registry.by_address(self.address) if self.address else None
        model,memory,evaluation=self.metadata()
        lat=sorted(self.latencies)
        session=dict(self.session)
        session.update(latency_count=len(lat),latency_mean_ms=statistics.mean(lat) if lat else None,latency_p50_ms=statistics.median(lat) if lat else None,latency_p95_ms=lat[min(len(lat)-1,math.ceil(len(lat)*.95)-1)] if lat else None)
        age=None if self.last_sensor_read is None else max(0,self.clock()-self.last_sensor_read)
        return {'connection':state,'connected':connected,'operation':self.operation,
                'address':self.address,'suggested_address':self.suggested_address,
                'connecting_address':self.connecting_address,
                'failed_address':self.failed_address,
                'last_device_alias':last_device.get('alias') if last_device else None,
                'connected_at':self.connected_at,'details':self.details,'display':self.display,
                'preferred_display':self.preferred_display,'last_error':self.last_error,
                'can_cancel':self.active_inference is not None,
                'history':list(self.history),'events':list(self.events),
                'uptime_seconds':round(time.monotonic()-self.started),
                'freshness':{'age_seconds':None if age is None else round(age),
                             'stale':not connected or age is None or age>300,
                             'next_read_seconds':None if not connected or age is None else max(0,round(self.refresh_seconds-age)),
                             'read_interval_seconds':self.refresh_seconds,'stale_after_seconds':300},
                'model':model,'memory':memory,'evaluation':evaluation,'session':session,
                'telemetry_history':list(self.telemetry_history),'diagnostics':self.diagnostics,'progress':self.progress,
                'devices':self.devices_snapshot(),'ai_status':self.details.get('ai_status','unknown')}

    def _identity(self, details, device):
        ai = bool(getattr(device, 'ai_available', False))
        match = bool(getattr(device, 'model_match', False))
        status = 'ready' if ai and match else 'model_mismatch' if ai else 'not_installed'
        info = details.get('model_info') or {}
        caps = [x for x in ('temperature','humidity','battery','lcd_read','ota') if details.get({'temperature':'temperature_c','humidity':'humidity_percent','battery':'battery_percent','lcd_read':'lcd_buffer_hex','ota':'ota_available'}[x]) is not None and details.get({'temperature':'temperature_c','humidity':'humidity_percent','battery':'battery_percent','lcd_read':'lcd_buffer_hex','ota':'ota_available'}[x]) is not False]
        return status, info.get('model_tag'), caps

    def devices_snapshot(self):
        rows=self.registry.list_devices()
        for row in rows:
            row['is_connected']=bool(self.connected and row['id']==self.active_registry_id)
            if row['is_connected']:
                row.update(current_address=self.address, current_ai_status=self.details.get('ai_status','unknown'))
        return rows

    async def scan(self):
        async with self.exclusive('scanning'):
            if self.connected:
                raise PanelError('Disconnect before scanning. The known address can be reused without scanning.',409,'already_connected')
            self.event('info','Scanning nearby thermometers for 6 seconds…')
            found = await self.scanner(timeout=6,return_adv=True)
            rows=[]
            for device,adv in found.values():
                name = adv.local_name or device.name or ''
                service_ids={str(x).lower() for x in (adv.service_uuids or [])}
                markers=('lywsd','atc_','thermoreply','xiaomi','mijia','mho-','miaomiao','cgg1','cgdk','mjwsd','qingping')
                if any(s in name.lower() for s in markers) or service_ids.intersection({DATA_UUID,'0000181a-0000-1000-8000-00805f9b34fb','0000180f-0000-1000-8000-00805f9b34fb','0000fe95-0000-1000-8000-00805f9b34fb'}):
                    service_uuids=sorted(str(x) for x in (adv.service_uuids or []))
                    rows.append({'address':device.address.upper(),'name':name or 'Thermometer','rssi':adv.rssi,
                                 'service_uuids':service_uuids,'ai_service_seen':DATA_UUID in service_uuids,
                                 'known':self.registry.by_address(device.address) is not None})
            rows.sort(key=lambda x:x['rssi'] if isinstance(x['rssi'],(int,float)) else -999,reverse=True)
            self.event('info',f'Scan finished: {len(rows)} candidate(s). Windows may hide advertisements; use a known MAC if needed.')
            return {'devices':rows}

    async def connect(self, address, display='auto', known_address=True, alias=None, persist_preference=True):
        if not isinstance(address,str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}',address.strip()):
            raise PanelError('Enter a Bluetooth MAC such as AA:BB:CC:DD:EE:FF.')
        if display not in ('auto','nines','thermometer') or not isinstance(known_address,bool):
            raise PanelError('Invalid connection options.')
        async with self.exclusive('connecting'):
            if self.connected: raise PanelError('Disconnect the current device before connecting.',409,'already_connected')
            if self.device:
                try: await self.device.__aexit__(None,None,None)
                except Exception: pass
                self.device=None
            self.connection='connecting'
            self.connecting_address=address.strip().upper()
            self.failed_address=None
            candidate=None
            try:
                candidate=self.factory(address.strip().upper(),known_address)
                # Connecting to a thermometer is strictly observational: no automatic screen
                # mode, retention reset, configuration write, or OTA action.
                for attr,value in (('allow_non_ai',True),('allow_model_mismatch',True),('reset_on_connect',False)):
                    try: setattr(candidate,attr,value)
                    except Exception: pass
                if hasattr(candidate,'expected_model_tag'):
                    candidate.expected_model_tag=self.expected_model_tag
                async with asyncio.timeout(50):
                    await candidate.__aenter__()
                    details=await self.reader(candidate)
                    display_state={}
                    # Only ask the custom, positively identified firmware for its external
                    # display state. Stock devices get standard GATT reads only.
                    if getattr(candidate,'ai_available',False) and getattr(candidate,'model_match',False) and details.get('model_info'):
                        try:
                            async with self.display_factory(candidate.client,candidate) as screen:
                                display_state=await screen.set_mode('keep')
                        except Exception as error:
                            display_state={'read_error':str(error)[:160]}
                self.device=candidate
                candidate.progress_callback=lambda value: setattr(self,"progress",value)
                self.session["connections"]+=1
                self.session["mtu"]=getattr(candidate.client,"mtu_size",None)
                self.diagnostics["last_connected_at"]=now()
                self.details,self.display=details,display_state
                self.last_sensor_read=self.last_identity_read=self.clock()
                self.record_read()
                self.last_refresh_attempt=None
                self.address=address.strip().upper()
                self.last_rssi=None
                if persist_preference:
                    self.suggested_address=self.address
                self.preferred_display=display if getattr(candidate,'ai_available',False) else 'keep'
                found=self.registry.by_address(self.address)
                self.active_registry_id=found['id'] if found else None
                if self.active_registry_id:
                    status,tag,caps=self._identity(details,candidate)
                    self.registry.update_identity(self.active_registry_id,self.address,details,details.get('device_kind','unknown'),status,tag,caps,self.last_rssi)
                    self.registry.record_reading(self.active_registry_id,details,self.last_rssi)
                self.active_connection_id=None
                if self.active_registry_id:
                    self.active_connection_id,self.connected_at_db=self.registry.connection_started(self.active_registry_id)
                if alias:
                    self.active_registry_id=self.registry.save(alias,self.address,details,
                        'thermoreply' if details.get('model_info') else details.get('device_kind','unknown'),
                        *self._identity(details,candidate)[:1], ai_model_tag=self._identity(details,candidate)[1],
                        capabilities=self._identity(details,candidate)[2])
                    self.active_connection_id,self.connected_at_db=self.registry.connection_started(self.active_registry_id)
                if persist_preference:
                    self.save_settings()
                self.connected_at=now()
                self.connection='connected'
                self.connecting_address=None
                self.failed_address=None
                self.last_error=None
                self.event('success',f'Connected read-only to {details.get("name") or "BLE device"} · AI: {details.get("ai_status","unknown")}.')
            except BaseException:
                self.failed_address=self.connecting_address
                if candidate:
                    try:
                        async with asyncio.timeout(5): await candidate.__aexit__(None,None,None)
                    except Exception: pass
                self.device=None
                self.connection='disconnected'
                self.connecting_address=None
                raise
        return await self.snapshot()

    async def cancel(self):
        task=self.active_inference
        if task and not task.done():
            task.cancel()
            try: await task
            except (asyncio.CancelledError,PanelError): pass
            self.event('info','AI request cancelled; device state cleared.')
            return {'cancelled':True}
        return {'cancelled':False}

    async def disconnect(self):
        await self.cancel()
        async with self.exclusive('disconnecting'):
            device,self.device=self.device,None
            try:
                if device:
                    async with asyncio.timeout(12):
                        await device.__aexit__(None,None,None)
            finally:
                if self.active_connection_id:
                    self.registry.connection_finished(self.active_connection_id,'disconnected')
                self.active_connection_id=None
                self.connection='disconnected'
                self.session['disconnects']+=int(device is not None)
                if device is not None:self.diagnostics['last_disconnected_at']=now()
                self.connected_at=None
                self.event('info','Disconnected. The volatile LCD setting remains until reset or changed.')
        return await self.snapshot()

    async def save_current_device(self, alias):
        if not isinstance(alias,str) or not alias.strip() or len(alias.strip())>48:
            raise PanelError('Enter a device name between 1 and 48 characters.')
        async with self.exclusive('saving device'):
            device=self.require_device()
            status,tag,caps=self._identity(self.details,device)
            self.active_registry_id=self.registry.save(alias,self.address,self.details,
                self.details.get('device_kind','unknown'),status,tag,caps,self.last_rssi)
            if not self.active_connection_id:
                self.active_connection_id,self.connected_at_db=self.registry.connection_started(self.active_registry_id)
            self.registry.record_reading(self.active_registry_id,self.details,self.last_rssi)
            self.event('success',f'Saved {alias.strip()} · AI status {status}.')
        return await self.snapshot()

    async def connect_most_recent_saved_device(self, persist_preference=False):
        """Connect read-only to the newest saved device without relying on a separate address preference."""
        saved=self.registry.most_recently_connected()
        if not saved:
            return {'status':'no_saved_device','alias':None}
        try:
            await self.connect(saved['address'],'auto',True,None,persist_preference)
        except Exception as error:
            self.last_error=f"Automatic connection to saved device {saved['alias']} failed: {str(error)[:180]}"
            self.event('error',self.last_error)
            return {'status':'failed','alias':saved['alias'],'error':self.last_error}
        return {'status':'connected','alias':saved['alias']}

    async def forget_device(self, device_id):
        if self.connected and str(device_id)==self.active_registry_id:
            raise PanelError('Disconnect this device before removing it from the saved list.',409,'device_connected')
        if not self.registry.forget(str(device_id)):
            raise PanelError('Saved device was not found.',404,'device_not_found')
        self.event('info','Saved device hidden from the device list; local history retained.')
        return await self.snapshot()

    async def switch_device(self, device_id):
        item=self.registry.get(str(device_id))
        if not item: raise PanelError('Saved device was not found.',404,'device_not_found')
        if self.connected and self.active_registry_id==item['id']:
            return await self.snapshot()
        if self.connected:
            await self.disconnect()
        return await self.connect(item['address'],'auto',True)

    async def refresh(self):
        async with self.exclusive('refreshing'):
            await self._refresh_locked(True)
            self.last_error=None
            self.event('info','Live device information refreshed.')
        return await self.snapshot()

    async def _refresh_locked(self, full=False):
        device=self.require_device()
        self.last_refresh_attempt=self.clock()
        if full:
            details=await self.reader(device)
            display=self.display
            if getattr(device,'ai_available',False) and getattr(device,'model_match',False) and details.get('model_info'):
                try:
                    async with self.display_factory(device.client,device) as screen:
                        display=await screen.set_mode('keep')
                except Exception as error:
                    display={'read_error':str(error)[:160]}
            self.details,self.display=details,display
            self.last_identity_read=self.clock()
        else:
            self.details.update(await self.sensor_reader(device))
            await self._refresh_lcd_symbols(device)
        self.last_sensor_read=self.clock()
        self.record_read()
        if self.active_registry_id:
            status,tag,caps=self._identity(self.details,device)
            self.registry.update_identity(self.active_registry_id,self.address,self.details,
                self.details.get('device_kind','unknown'),status,tag,caps,self.last_rssi)
            self.registry.record_reading(self.active_registry_id,self.details,self.last_rssi)
        self.last_error=None

    async def _refresh_lcd_symbols(self, device=None):
        """Read the physical LCD icon bits without writing comfort settings to flash."""
        device=device or self.device
        if device is None or not getattr(device,'ai_available',False) or self.preferred_display=='nines':
            return
        try:
            async with self.display_factory(device.client,device) as screen:
                symbols=await screen.read_lcd_symbols()
            self.display.update(symbols)
            self.display['symbols_updated_at']=now()
        except Exception as error:
            # LCD preview is supplementary; a symbol read failure must not break sensor reads.
            self.display['symbols_error']=str(error)

    async def refresh_if_due(self):
        if not self.connected or self.lock.locked(): return False
        current=self.clock()
        if self.last_sensor_read is not None and current-self.last_sensor_read<self.refresh_seconds: return False
        if self.last_refresh_attempt is not None and current-self.last_refresh_attempt<10: return False
        full=self.last_identity_read is None or current-self.last_identity_read>=self.identity_seconds
        try:
            async with self.exclusive('updating readings'):
                await self._refresh_locked(full)
            return True
        except PanelError as error:
            self.diagnostics.update(last_failed_read=now(),last_read_error=str(error))
            return False

    async def set_display(self, mode):
        if mode not in ('auto','nines','thermometer'): raise PanelError('Unknown display mode.')
        async with self.exclusive('updating display'):
            device=self.require_device()
            if not getattr(device,'ai_available',False) or not getattr(device,'model_match',False):
                raise PanelError('Screen controls are available only on a ThermoReply device with a matching local model.',409,'screen_control_unavailable')
            async with self.display_factory(device.client,device) as screen:
                self.display=await screen.set_mode(mode)
            self.preferred_display=mode
            self.save_settings()
            self.event('success',f'Display set to {mode}; settings read back from the device.')
        return await self.snapshot()

    async def infer(self, source):
        if not self.connected:
            raise PanelError('Connect the thermometer first.',409,'not_connected')
        if not getattr(self.device,'ai_available',False) or not getattr(self.device,'model_match',False):
            raise PanelError('AI inference is available only when a matching ThermoReply model is detected.',409,'ai_unavailable')
        if not isinstance(source,str) or not source.strip(): raise PanelError('Enter a short Python snippet.',400,'empty_input')
        if len(source)>MAX_SOURCE or source.strip('\r\n').count('\n')>=MAX_LINES:
            raise PanelError('Use one to three lines and at most 1,024 characters.',400,'input_too_long')
        try: tokens=prompt_ids(source)
        except (tokenize.TokenError,IndentationError,SyntaxError,ValueError) as error:
            raise PanelError('The Python snippet could not be tokenized. Check brackets, quotes and indentation.',400,'tokenization_error') from error
        if not 1<=len(tokens)<=MAX_QUESTION or any(t<5 or t>=len(ALPHABET) for t in tokens):
            raise PanelError(f'Use at most {MAX_QUESTION} supported source tokens. Unsupported characters cannot be sent.',400,'unsupported_input')
        await self.refresh_if_due()
        async with self.exclusive('running inference'):
            device=self.require_device()
            self.active_inference=asyncio.current_task()
            self.session["submitted"]+=1
            try:
                async with asyncio.timeout(40):
                    result=await device.infer(source)
                if not self.connected: raise RuntimeError('Bluetooth disconnected during inference.')
                if self.preferred_display!='nines':
                    await self._refresh_lcd_symbols(device)
                record={'id':self.counter+1,'at':now(),'code':source,**result}
                self.history.append(record)
                self.session["completed"]+=1
                self.latencies.append(result.get("client_total_ms",result["ble_total_ms"]))
                self.latencies=self.latencies[-1000:]
                self.last_error=None
                self.event('success',f'Device replied: {result["answer"]} · {result["device_compute_us"]/1000:.1f} ms compute.')
                return record
            except (asyncio.CancelledError,TimeoutError) as error:
                self.session["cancelled" if isinstance(error,asyncio.CancelledError) else "failed"]+=1
                self.progress={"stage":"cancelled" if isinstance(error,asyncio.CancelledError) else "failed"}
                if self.connected:
                    try:
                        async with asyncio.timeout(5): await device.cancel()
                    except Exception:
                        await device.__aexit__(None,None,None)
                        self.device=None
                        self.connection='disconnected'
                raise PanelError('Request cancelled.' if isinstance(error,asyncio.CancelledError) else 'Device response timed out. Reconnect and try again.',409 if isinstance(error,asyncio.CancelledError) else 504,'cancelled' if isinstance(error,asyncio.CancelledError) else 'timeout') from error
            except Exception:
                if self.connected:
                    try:
                        async with asyncio.timeout(5): await device.cancel()
                    except Exception:
                        await device.__aexit__(None,None,None)
                        self.device=None
                        self.connection='disconnected'
                self.session["failed"]+=1
                self.progress={"stage":"failed"}
                raise
            finally:
                self.active_inference=None

    async def clear_history(self):
        self.history.clear()
        return {'cleared':True}

    def clear_private_diagnostics(self, preserve_device_addresses=()):
        """Clear diagnostics while preserving record folders for saved devices that remain active."""
        root=Path(self.settings_file).parent.resolve() if self.settings_file else (Path(__file__).parent/'.private').resolve()
        preserved={re.sub(r'[^0-9A-F]','',str(address).upper()) for address in preserve_device_addresses}
        files=set()
        for pattern in ('panel-hardware-test-*.json','panel-pre-v013-state.json','panel-process.json',
                        'panel*.log','panel*.stdout.log','panel*.stderr.log'):
            files.update(root.glob(pattern))
        records_to_clear=[]
        for records in root.glob('*/records'):
            if records.is_dir():
                folder_address=re.sub(r'[^0-9A-F]','',records.parent.name.upper())
                if folder_address in preserved:
                    continue
                records_to_clear.append(records)
                files.update(path for path in records.rglob('*') if path.is_file())
        backup=root/'backups'
        if backup.is_dir():
            files.update(path for path in backup.rglob('*') if path.is_file())
        removed=[]
        skipped=[]
        for path in sorted(files,key=lambda item:str(item)):
            resolved=path.resolve()
            if not resolved.is_relative_to(root):
                continue
            try:
                path.unlink()
                removed.append(path.name)
            except OSError:
                skipped.append(path.name)
        record_dirs=records_to_clear
        directories=[root/'backups',*record_dirs,*(item.parent for item in record_dirs)]
        for directory in sorted(set(directories),key=lambda item:len(item.parts),reverse=True):
            try: directory.rmdir()
            except OSError: pass
        try: backup.rmdir()
        except OSError: pass
        return {'removed':len(removed),'skipped':skipped}

    async def reset_local_data(self, clear_session=True, clear_devices=False, clear_preferences=False,
                               clear_diagnostics=False):
        """Disconnect and clear only the explicitly selected local panel data."""
        if not all(isinstance(value, bool) for value in (clear_session, clear_devices, clear_preferences, clear_diagnostics)):
            raise PanelError('Reset options must be true or false.')
        await self.disconnect()
        self.active_registry_id=None
        self.active_connection_id=None
        if clear_session:
            self.history.clear()
            self.events.clear()
            self.counter=0
            self.telemetry_history.clear()
            self.latencies.clear()
            self.session={key:0 for key in ('submitted','completed','cancelled','failed','connections','disconnects')}
            self.diagnostics={'last_successful_read':None,'last_failed_read':None,'last_read_error':None}
            self.details={}
            self.display={}
            self.progress={'stage':'idle'}
            self.last_sensor_read=self.last_identity_read=self.last_refresh_attempt=None
            self.connected_at=None
            self.last_error=None
        if clear_devices:
            self.registry.clear_all()
        if clear_preferences:
            self.suggested_address=''
            self.address=None
            self.preferred_display='auto'
            self.save_settings()
        preserved_addresses=[item['address'] for item in self.registry.list_devices()] if not clear_devices else []
        diagnostics_result=self.clear_private_diagnostics(preserved_addresses) if clear_diagnostics else {'removed':0,'skipped':[]}
        detail=f" Diagnostics removed: {diagnostics_result['removed']}; skipped: {len(diagnostics_result['skipped'])}." if clear_diagnostics else ''
        if not clear_session:
            self.event('info','Local panel reset completed. Selected local data was cleared; firmware and model files were not changed.'+detail)
        connection_result={'status':'saved_devices_cleared','alias':None} if clear_devices else await self.connect_most_recent_saved_device(False)
        result=await self.snapshot()
        result['reset_summary']={'diagnostics_removed':diagnostics_result['removed'],
                                 'diagnostics_skipped':diagnostics_result['skipped'],
                                 'auto_connect':connection_result['status'],
                                 'auto_connect_alias':connection_result.get('alias')}
        return result

    async def watch_connection(self):
        while True:
            await asyncio.sleep(2)
            if self.device and not self.connected and not self.lock.locked():
                self.session['disconnects']+=1
                self.diagnostics['last_disconnected_at']=now()
                if self.active_connection_id:
                    self.registry.connection_finished(self.active_connection_id,'connection_lost',self.last_error)
                    self.active_connection_id=None
                self.connection='connection_lost'
                self.last_error='Bluetooth connection lost. Reconnect when the device is available.'
                self.event('warning',self.last_error)
                try: await self.device.__aexit__(None,None,None)
                except Exception: pass
                self.device=None
            await self.refresh_if_due()
