"""Independent host audit: delivery confirmation requires validated raw output.

The GATT transcript is deterministic and does not access a BLE radio. Counts
refer to application payloads, not link-layer Bluetooth bytes.
"""
import struct
import unittest

from ble_client import ThermoReplyBLE
from thermoreply import encode


class TranscriptGATT:
    mtu_size = 23

    def __init__(self, device, malformed_done=False):
        self.device = device
        self.malformed_done = malformed_done
        self.writes = []

    async def write_gatt_char(self, uuid, payload, response):
        payload = bytes(payload)
        self.writes.append(payload)
        opcode, seq = payload[:2]
        packets = []
        if opcode == 2:
            packets = [bytes([0x82, seq, payload[2], 1])]
        elif opcode == 3:
            # Source token IDs are uint16 little-endian values; payload size
            # therefore advances the accepted token offset by half its bytes.
            packets = [bytes([0x83, seq, payload[2] + (len(payload) - 3) // 2, 1])]
        elif opcode == 4:
            answer = encode('not sure')
            packets = [
                bytes([0x84, seq, 0, 2]),
                bytes([0x93, seq, 3, 3]),
                bytes([0x93, seq, 5, 5]),
                bytes([0x93, seq, 7, 7]),
                bytes([0x90, seq, 0, len(answer)]) + bytes(answer),
                bytes([0x92, seq, 0, 8]) + struct.pack('<III', 200000, 100000, 210000),
                bytes([0x91, seq, len(answer) + int(self.malformed_done), 0])
                + struct.pack('<IIH', 300000, 310000, 12)
                + struct.pack('<HHH', 33003, 33003, 31440),
            ]
        elif opcode == 8:
            packets = [bytes([0x88, seq, 0, 0])]
        for packet in packets:
            self.device.queue.put_nowait(packet)


class DeliveryAudit(unittest.IsolatedAsyncioTestCase):
    def make_client(self, malformed_done=False):
        device = ThermoReplyBLE('unused-test-address')
        device.ai_available = True
        device.model_match = True
        device.info = {'capabilities': 0x07, 'model_tag': 'test-model', 'clock_mhz': 48}
        device.client = TranscriptGATT(device, malformed_done)
        return device

    async def test_validated_reply_is_confirmed_with_decode_only_rate(self):
        device = self.make_client()
        result = await device.infer_tokens([5])
        self.assertEqual(result['answer'], 'not sure')
        self.assertTrue(result['delivery_confirmed'])
        self.assertEqual(result['answer_tokens'], encode('not sure'))
        self.assertEqual(result['device_prefill_us'], 200000)
        self.assertEqual(result['device_decode_us'], 100000)
        self.assertEqual(result['device_first_token_us'], 210000)
        self.assertEqual(result['device_prefill_us'] + result['device_decode_us'],
                         result['device_compute_us'])
        # Eight output character IDs / 0.1 second decode, not total compute.
        self.assertAlmostEqual(result['decode_tokens_per_second'], 80.0)
        self.assertEqual([packet[0] for packet in device.client.writes], [2, 3, 4, 8])
        self.assertEqual(result['transport']['tx_packets'], 4)
        self.assertEqual(result['transport']['rx_packets'], 10)
        self.assertEqual(result['transport']['tx_bytes'], sum(map(len, device.client.writes)))
        self.assertEqual(result['transport']['mtu'], 23)
        stages = [stage['stage'] for stage in result['stages']]
        self.assertEqual(stages[0:2], ['accepting', 'input_transfer'])
        self.assertIn('generating', stages)
        self.assertIn('reply_transfer', stages)
        self.assertEqual(stages[-2:], ['confirming', 'confirmed'])
        self.assertGreaterEqual(result['timings_ms']['total'], result['timings_ms']['input_transfer'])
        self.assertGreaterEqual(result['timings_ms']['confirmation'], 0)

    async def test_malformed_done_never_acknowledges_delivery(self):
        device = self.make_client(malformed_done=True)
        with self.assertRaisesRegex(RuntimeError, 'DONE'):
            await device.infer_tokens([5])
        self.assertNotIn(8, [packet[0] for packet in device.client.writes])
        self.assertNotEqual(device.progress['stage'], 'confirmed')


if __name__ == '__main__':
    unittest.main()
