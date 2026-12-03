"""Regression cases for delayed WinRT notifications across app sessions."""
import unittest

from ble_client import ThermoReplyBLE, DeviceError


class DelayedNotificationTest(unittest.IsolatedAsyncioTestCase):
    async def test_old_done_is_not_a_cancel_ack(self):
        client=ThermoReplyBLE('unused')
        client.queue.put_nowait(bytes([0x91,2,16,0])+bytes(16))
        ack=bytes([0x85,2,0,0])
        client.queue.put_nowait(ack)
        self.assertEqual(await client.receive(2,expected=0x85),ack)

    async def test_info_ignores_old_timeout_but_not_ota(self):
        client=ThermoReplyBLE('unused')
        client.queue.put_nowait(bytes([0xe0,1,9,0]))
        info=bytes([0x81,1,1,0])+bytes(16)
        client.queue.put_nowait(info)
        self.assertEqual(await client.receive(1,expected=0x81),info)
        client.queue.put_nowait(bytes([0xe0,1,8,0]))
        with self.assertRaises(DeviceError):
            await client.receive(1,expected=0x81)

    async def test_reserved_reset_drains_old_request_packets(self):
        client=ThermoReplyBLE('unused')
        client.queue.put_nowait(bytes([0xe0,3,9,0]))
        client.queue.put_nowait(bytes([0x90,3,0,1,5]))
        ack=bytes([0x85,0,0,0])
        client.queue.put_nowait(ack)
        self.assertEqual(await client.receive(0,expected=0x85),ack)


if __name__=='__main__':
    unittest.main()
