"""Read device telemetry and control pvvx's volatile external LCD values."""
import asyncio
from datetime import datetime, timezone
import struct

CFG_UUID = '00001f1f-0000-1000-8000-00805f9b34fb'
OTA_UUID = '00010203-0405-0607-0809-0a0b0c0d2b12'
XIAOMI_LYWSD_DATA_UUID = 'ebe0ccc1-7a0a-4b0c-8a1a-6ff2997da3a6'
NINES = bytes.fromhex('2206276300ffff00')
NORMAL = bytes.fromhex('2200000000000000')


def decode_lcd_symbols(packet):
    """Decode the read-only LYWSD03MMC LCD buffer returned by command 0x60."""
    packet=bytes(packet)
    if len(packet)!=7 or packet[0]!=0x60:
        raise RuntimeError(f'Unexpected LCD buffer response: {packet.hex()}')
    raw=packet[1:]
    flags=raw[2]
    unit_bits=flags & 0xe0
    unit={0xa0:'C',0x60:'F'}.get(unit_bits)
    return {
        'lcd_buffer_hex':raw.hex(),
        'smiley_state':flags & 0x07,
        'ble_symbol':bool(flags & 0x10),
        'low_battery_symbol':bool(raw[1] & 0x08),
        'humidity_percent_symbol':bool(raw[0] & 0x08),
        'temperature_unit':unit,
    }


def now():
    return datetime.now(timezone.utc).isoformat()


async def read_details(device):
    client = device.client
    fields = {'service_uuids': sorted(str(s.uuid) for s in client.services)}
    async with asyncio.timeout(20):
        for code, name in [('2a00','name'),('2a24','model'),('2a26','firmware'),
                           ('2a27','hardware'),('2a28','software'),('2a29','manufacturer')]:
            uuid=f'0000{code}-0000-1000-8000-00805f9b34fb'
            if not client.services.get_characteristic(uuid):
                continue
            try:
                data = await client.read_gatt_char(uuid,use_cached=False)
                fields[name] = bytes(data).decode('utf-8',errors='replace').rstrip('\0')
            except Exception:
                fields.setdefault('unavailable_fields',[]).append(name)
        fields.update(await read_sensors(device))
        fields['model_info'] = await device.get_info() if getattr(device,'ai_available',False) else None
    fields.setdefault('name', getattr(getattr(client,'_device',None),'name',None) or 'BLE device')
    fields.setdefault('model', fields['name'])
    fields.setdefault('firmware', None)
    fields.setdefault('hardware', None)
    fields.setdefault('manufacturer', None)
    model_and_name=(fields.get('model','')+' '+fields.get('name','')).lower()
    fields['device_kind'] = 'thermoreply' if fields['model_info'] else 'mi-thermometer' if any(
        marker in model_and_name for marker in ('lywsd','mho-c','cgg1','cgdk','mjwsd','xiaomi','mijia','miaomiao')
    ) else 'ble-device'
    fields['ai_status'] = ('ready' if getattr(device,'model_match',False) else 'model_mismatch') if fields['model_info'] else 'not_installed'
    fields['ota_available'] = bool(client.services.get_characteristic(OTA_UUID))
    fields['cfg_available'] = bool(client.services.get_characteristic(CFG_UUID))
    fields['updated_at'] = now()
    fields['identity_updated_at'] = fields['updated_at']
    return fields


async def read_sensors(device):
    fields={'read_errors':[]}
    async with asyncio.timeout(12):
        for code,name,divisor in [('2a6e','temperature_c',100),('2a6f','humidity_percent',100),('2a19','battery_percent',1)]:
            uuid=f'0000{code}-0000-1000-8000-00805f9b34fb'
            if not device.client.services.get_characteristic(uuid):
                continue
            try:
                data=bytes(await device.client.read_gatt_char(uuid,use_cached=False))
                if not data or (code!='2a19' and len(data)<2): raise ValueError('short characteristic value')
                value=int.from_bytes(data,'little',signed=code=='2a6e')/divisor
                if name=='temperature_c' and not -80<=value<=100: raise ValueError('temperature outside plausible range')
                if name=='humidity_percent' and not 0<=value<=100: raise ValueError('humidity outside 0–100%')
                if name=='battery_percent' and not 0<=value<=100: raise ValueError('battery outside 0–100%')
                fields[name]=value
            except Exception as error:
                fields['read_errors'].append({'field':name,'error':str(error)[:120]})
        # Stock LYWSD03MMC exposes temperature, humidity and battery voltage in
        # this read-only 5-byte characteristic. No CCCD subscription or write is
        # required; firmware variants that omit it remain usable via standard GATT.
        if device.client.services.get_characteristic(XIAOMI_LYWSD_DATA_UUID):
            try:
                raw=bytes(await device.client.read_gatt_char(XIAOMI_LYWSD_DATA_UUID,use_cached=False))
                if len(raw)<5: raise ValueError(f'expected 5 bytes, received {len(raw)}')
                temperature=struct.unpack('<h',raw[0:2])[0]/100.0
                humidity=raw[2]
                voltage=int.from_bytes(raw[3:5],'little')
                if not -80<=temperature<=100: raise ValueError('temperature outside plausible range')
                if not 0<=humidity<=100: raise ValueError('humidity outside 0–100%')
                if not 1500<=voltage<=4000: raise ValueError('battery voltage outside plausible range')
                fields.update(temperature_c=temperature,humidity_percent=float(humidity),battery_mv=voltage,
                              sensor_protocol='LYWSD03MMC read-only GATT')
            except Exception as error:
                fields['read_errors'].append({'field':'xiaomi_sensor','error':str(error)[:120]})
    if not any(k in fields for k in ('temperature_c','humidity_percent','battery_percent')):
        fields['read_errors'].append({'field':'sensors','error':'No readable standard sensor characteristics found'})
    fields['updated_at']=now()
    return fields


class DisplayControl:
    """Used only while the caller owns the BLE operation lock."""
    def __init__(self, client, device=None):
        self.client = client
        self.device = device
        self.queue = asyncio.Queue()

    async def __aenter__(self):
        await self.client.start_notify(CFG_UUID,lambda _,data:self.queue.put_nowait(bytes(data)))
        return self

    async def __aexit__(self,*_):
        if self.client.is_connected:
            await self.client.stop_notify(CFG_UUID)

    async def request(self, command):
        while not self.queue.empty(): self.queue.get_nowait()
        await self.client.write_gatt_char(CFG_UUID,command,response=True)
        async with asyncio.timeout(8):
            while True:
                packet = await self.queue.get()
                if packet and packet[0]==command[0]: return packet

    async def read_lcd_symbols(self):
        return decode_lcd_symbols(await self.request(b'\x60'))

    async def set_mode(self, mode):
        if mode not in ('auto','nines','thermometer','keep'):
            raise ValueError('Unknown display mode')
        info=getattr(self.device,'info',None) or {}
        native=bool(info.get('capabilities',0) & 0x01)
        if mode=='auto' and not native:
            raise RuntimeError('Automatic display requires advertised screen-control capability.')
        if native and mode!='keep':
            await self.device.auto_screen(mode=='auto')
        if mode!='keep':
            await self.request(NINES if mode=='nines' else NORMAL)
        settings = await self.request(b'\x22')
        if len(settings)!=8: raise RuntimeError('Unexpected LCD settings length')
        big,small,validity,flags = struct.unpack('<hhHB',settings[1:])
        if mode=='nines' and settings!=NINES:
            raise RuntimeError('Device did not accept the nines display settings')
        if mode=='thermometer' and validity!=0:
            raise RuntimeError('Device did not clear external LCD validity')
        # The main loop applies a display change at its next LCD update.
        # Poll the actual rendered buffer rather than treating an ACK as pixels.
        expected = bytes.fromhex('b7b710b7b7b7')
        deadline = asyncio.get_running_loop().time()+10
        while True:
            buffer = await self.request(b'\x60')
            matches = len(buffer)==7 and buffer[1:]==expected
            ready = matches if mode=='nines' else not matches if mode in ('auto','thermometer') else True
            if ready or asyncio.get_running_loop().time()>deadline:
                break
            await asyncio.sleep(.3)
        if mode=='nines' and not matches:
            raise RuntimeError(f'LCD settings accepted but rendered nines buffer not verified: {buffer.hex()}')
        if mode in ('auto','thermometer') and matches:
            raise RuntimeError('External values cleared but LCD has not returned to thermometer data')
        automatic=await self.device.auto_screen() if native else {'enabled':False,'phase':0}
        effective='auto' if automatic['enabled'] else mode
        lcd_symbols=decode_lcd_symbols(buffer)
        return {'mode':effective,'auto_enabled':automatic['enabled'],
                'activity':automatic['enabled'] and 1<=automatic['phase']<=9,
                'big_number_x10':big,'small_number':small,
                'validity_seconds':validity,'flags':flags,
                'settings_hex':settings.hex(),**lcd_symbols,
                'nines_buffer_verified':matches,'volatile':True,'updated_at':now()}
