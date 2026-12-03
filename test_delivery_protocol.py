"""Delivery confirmation and timing regression without a physical device."""
import struct
import unittest
from ble_client import ThermoReplyBLE
from thermoreply import CHARACTER_IDS

class DeliveryProtocolTest(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,malformed=False):
        device=ThermoReplyBLE('unused')
        device.ai_available=True;device.model_match=True
        device.info={'capabilities':0x07,'model_tag':'test','clock_mhz':48}
        stages=[]
        device.progress_callback=lambda state:stages.append(state['stage'])
        writes=[]
        write_modes=[]
        class Transport:
            mtu_size=23
            async def write_gatt_char(self,uuid,p,response=True):
                writes.append(bytes(p)); write_modes.append((p[0],response)); op,seq=p[:2]
                if op==2: frames=[bytes([0x82,seq,p[2],1])]
                elif op==3: frames=[bytes([0x83,seq,p[2]+(len(p)-3)//2,1])]
                elif op==4:
                    frames=[bytes([0x84,seq,0,2]),bytes([0x93,seq,3,3]),bytes([0x93,seq,5,5]),
                            bytes([0x90,seq,0,1,5]),bytes([0x92,seq,0,8])+struct.pack('<III',100,200,250),
                            bytes([0x91,seq,2 if malformed else 1,0])+struct.pack('<IIHHHH',300,400,4,1000,1000,32000)]
                elif op==8:frames=[bytes([0x88,seq,0,0])]
                else:raise AssertionError(op)
                for frame in frames:device.queue.put_nowait(frame)
        device.client=Transport()
        if malformed:
            with self.assertRaisesRegex(RuntimeError,"DONE length"):
                await device.infer_tokens([5])
            self.assertNotIn(8,[p[0] for p in writes])
            self.assertIsNone(device.transport)
            return
        result=await device.infer_tokens([5])
        self.assertTrue(result['delivery_confirmed'])
        self.assertEqual(writes[-1][0],8)
        self.assertIn((4,False),write_modes)
        self.assertTrue(all(response for op,response in write_modes if op in (2,3,8)))
        self.assertEqual(result['device_prefill_us'],100)
        self.assertEqual(result['device_decode_us'],200)
        self.assertEqual(result['decode_tokens_per_second'],5000)
        self.assertEqual(result['transport']['tx_packets'],4)
        self.assertEqual(stages[-2:],['confirming','confirmed'])
        self.assertIn('generating',stages)
        self.assertIsNone(device.transport)

    async def test_metrics_and_result_are_confirmed_before_success(self):
        await self.exercise()

    async def test_malformed_done_is_never_confirmed(self):
        await self.exercise(True)

    async def test_large_token_ids_are_transmitted_as_uint16(self):
        device=ThermoReplyBLE('unused')
        device.ai_available=True;device.model_match=True
        device.info={'capabilities':0x07,'model_tag':'test','clock_mhz':48}
        writes=[]
        class Transport:
            mtu_size=23
            async def write_gatt_char(self,uuid,p,response=True):
                writes.append(bytes(p)); op,seq=p[:2]
                if op==2: frames=[bytes([0x82,seq,p[2],1])]
                elif op==3: frames=[bytes([0x83,seq,p[2]+(len(p)-3)//2,1])]
                elif op==4:
                    frames=[bytes([0x84,seq,0,2]),bytes([0x90,seq,0,1,5]),
                            bytes([0x92,seq,0,8])+struct.pack('<III',100,200,250),
                            bytes([0x91,seq,1,0])+struct.pack('<IIHHHH',300,400,4,1000,1000,32000)]
                elif op==8:frames=[bytes([0x88,seq,0,0])]
                else:raise AssertionError(op)
                for frame in frames:device.queue.put_nowait(frame)
        device.client=Transport()
        token=max(CHARACTER_IDS.values())
        await device.infer_tokens([token])
        self.assertGreater(token,255)
        self.assertEqual(writes[1][3:],struct.pack('<H',token))

    async def test_run_write_failure_cancels_active_device_job(self):
        device=ThermoReplyBLE('unused')
        device.ai_available=True;device.model_match=True
        device.info={'capabilities':0x07,'model_tag':'test','clock_mhz':48}
        writes=[]
        class Transport:
            is_connected=True
            mtu_size=23
            async def write_gatt_char(self,uuid,p,response=True):
                writes.append((bytes(p),response))
                op,seq=p[:2]
                if op==2: device.queue.put_nowait(bytes([0x82,seq,p[2],1]))
                elif op==3: device.queue.put_nowait(bytes([0x83,seq,p[2]+(len(p)-3)//2,1]))
                elif op==4: raise OSError('simulated RUN transport failure')
                elif op==5: device.queue.put_nowait(bytes([0x85,seq,0,0]))
                else: raise AssertionError(op)
        device.client=Transport()
        with self.assertRaisesRegex(OSError,'simulated RUN transport failure'):
            await device.infer_tokens([5])
        self.assertEqual([packet[0] for packet,_ in writes], [2,3,4,5])
        self.assertFalse(writes[2][1])
        self.assertTrue(writes[3][1])
        self.assertIsNone(device.transport)

if __name__=='__main__':unittest.main()
