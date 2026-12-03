"""BLE client: preprocessing on the host, all neural inference on the device."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import struct
import time

from bleak import BleakClient, BleakScanner
from thermoreply import ALPHABET, MAX_QUESTION, decode, prompt_ids

DATA_UUID = "c7b1d101-3e04-4c5c-9d40-8048f62c26b0"
MODEL_TAG = hashlib.sha256((Path(__file__).parent / "artifacts/model_int8.h").read_bytes()).digest()[:8]


class DeviceError(RuntimeError):
    def __init__(self, packet):
        self.packet = packet
        self.code = packet[2] if len(packet) > 2 else None
        super().__init__(f"Device protocol error {self.code}: {packet.hex()}")


class ThermoReplyBLE:
    def __init__(self, address, known_address=False, expected_model_tag=None):
        self.address = address
        self.known_address = known_address
        self.queue = asyncio.Queue()
        self.sequence = 0
        self.info = None
        self.client = None
        self.cancelled_phase_on_connect = None
        self.progress_callback = None
        self.progress = {"stage":"idle"}
        self.transport = None
        self.stage_history = []
        self.expected_model_tag = expected_model_tag or MODEL_TAG
        self.allow_non_ai = False
        self.allow_model_mismatch = False
        self.reset_on_connect = True
        self.model_match = None
        self.ai_available = False

    async def __aenter__(self):
        if self.known_address:
            self.client = BleakClient(self.address,timeout=25,
                                      winrt={"use_cached_services":False,"address_type":"public"})
            if type(self.client._backend).__module__ != "bleak.backends.winrt.client":
                raise RuntimeError("--known-address requires the pinned Bleak WinRT backend")
            self.client._backend._device_info=int(self.address.replace(":",""),16)
        else:
            device = await BleakScanner.find_device_by_address(self.address, timeout=60)
            if not device:
                raise RuntimeError("Thermometer not advertising")
            self.client = BleakClient(device, timeout=25, winrt={"use_cached_services": False})
        await self.client.connect()
        try:
            if not self.client.services.get_characteristic(DATA_UUID):
                if not self.allow_non_ai:
                    raise RuntimeError("ThermoReply inference service not found")
                self.info = None
                self.ai_available = False
                self.model_match = False
                return self
            self.ai_available = True
            await self.client.start_notify(DATA_UUID, lambda _, data: self.queue.put_nowait(bytes(data)))
            self.info = await self.get_info()
            self.model_match = bytes.fromhex(self.info["model_tag"]) == self.expected_model_tag
            if not self.model_match and not self.allow_model_mismatch:
                raise RuntimeError("Device model tag differs from the local exported model")
            # WinRT may share/retain the physical BLE link after a previous
            # application session closes. Explicitly abandon any old job.
            if self.reset_on_connect:
                if self.info['phase'] != 0:
                    self.cancelled_phase_on_connect=self.info['phase']
                # Request ID 0 is reserved for clearing stale device work.
                await self.exchange(bytes([5,0]),0x85)
                self.info=await self.get_info()
                if self.info['phase'] != 0:
                    raise RuntimeError('Device did not return to idle after cancellation')
            return self
        except BaseException:
            await self.client.disconnect()
            raise

    async def __aexit__(self, *_):
        if self.client:
            if self.ai_available and self.client.is_connected:
                try: await self.client.stop_notify(DATA_UUID)
                except Exception: pass
            await self.client.disconnect()

    def next_sequence(self):
        self.sequence = self.sequence % 255 + 1
        return self.sequence

    def stage(self, name):
        self.progress = {"stage":name,"at":time.time()}
        self.stage_history.append(dict(self.progress))
        if self.progress_callback: self.progress_callback(self.progress)

    async def write_packet(self, packet):
        if self.transport is not None:
            self.transport["tx_packets"] += 1
            self.transport["tx_bytes"] += len(packet)
        # RUN starts potentially long MCU work. Send it as an ATT Write
        # Command and rely on the protocol-level 0x84 notification ACK.
        await self.client.write_gatt_char(DATA_UUID, packet, response=packet[0] != 4)

    async def receive(self, seq, timeout=30, expected=None):
        async with asyncio.timeout(timeout):
            while True:
                packet = await self.queue.get()
                if self.transport is not None:
                    self.transport["rx_packets"] += 1
                    self.transport["rx_bytes"] += len(packet)
                if len(packet) >= 2 and packet[1] == seq:
                    if packet[0] == 0xe0:
                        # A valid INFO cannot cause these input/job errors;
                        # they may be a delayed error from a prior session.
                        if expected==0x81 and len(packet)>2 and packet[2]!=8:
                            continue
                        raise DeviceError(packet)
                    if expected is not None:
                        allowed=(expected,) if isinstance(expected,int) else expected
                        if packet[0] not in allowed:
                            # An old RESULT may still be queued on a shared
                            # WinRT link; it is not this control command's ACK.
                            continue
                    return packet

    async def exchange(self, packet, expected=None):
        await self.write_packet(packet)
        result = await self.receive(packet[1],expected=expected)
        if expected is not None and result[0] != expected:
            raise RuntimeError(f"Unexpected reply: {result.hex()}")
        return result

    async def get_info(self):
        seq = self.next_sequence()
        p = await self.exchange(bytes([1, seq]), 0x81)
        if len(p) != 20:
            raise RuntimeError("Malformed INFO response")
        return {"protocol": p[2], "phase": p[3], "max_question": p[4], "max_answer": p[5],
                "hidden": p[6], "embedding": p[7], "model_tag": p[8:16].hex(),
                "clock_mhz": p[16], "capabilities": p[17],
                "workspace_bytes": int.from_bytes(p[18:20], "little")}

    async def cancel(self):
        seq = self.next_sequence()
        return await self.exchange(bytes([5, seq]), 0x85)

    async def auto_screen(self, enabled=None):
        if not (self.info.get('capabilities',0) & 0x01):
            raise RuntimeError('This device does not advertise automatic screen control.')
        seq=self.next_sequence()
        payload=bytes([7,seq]) if enabled is None else bytes([7,seq,int(bool(enabled))])
        packet=await self.exchange(payload,0x87)
        return {'enabled':bool(packet[2]),'phase':packet[3]}

    async def infer_tokens(self,tokens):
        if not self.ai_available:
            raise RuntimeError('This thermometer does not expose the ThermoReply AI service.')
        if not self.model_match:
            raise RuntimeError('The installed AI model has no matching local model profile.')
        try:
            return await self._infer_tokens(tokens)
        except BaseException:
            # Clear pending inference/display state when Windows cancels a GATT
            # operation but still considers the physical BLE link connected.
            if self.client and getattr(self.client, 'is_connected', False):
                try:
                    await asyncio.shield(self.cancel())
                except BaseException:
                    pass
            raise
        finally:
            self.transport=None

    async def _infer_tokens(self, tokens):
        if not 1 <= len(tokens) <= MAX_QUESTION or any(t < 5 or t >= len(ALPHABET) for t in tokens):
            raise ValueError(f"Input must contain 1..{MAX_QUESTION} supported source token IDs")
        seq = self.next_sequence()
        start = time.perf_counter()
        self.transport = {"tx_packets":0,"rx_packets":0,"tx_bytes":0,"rx_bytes":0,"mtu":getattr(self.client,"mtu_size",None)}
        self.stage_history=[]
        self.stage("accepting")
        await self.exchange(bytes([2, seq, len(tokens)]), 0x82)
        self.stage("input_transfer")
        # Token IDs are little-endian uint16 values. The extra byte preserves
        # the existing 20-byte ATT write limit while supporting vocabularies
        # larger than 255 entries.
        for offset in range(0, len(tokens), 8):
            chunk = tokens[offset:offset + 8]
            packed = struct.pack("<" + "H" * len(chunk), *chunk)
            reply = await self.exchange(bytes([3, seq, offset]) + packed, 0x83)
            if reply[2] != min(offset + 8, len(tokens)):
                raise RuntimeError("Device input offset mismatch")
        input_end = time.perf_counter()
        await self.exchange(bytes([4, seq]), 0x84)
        self.stage("prefill")
        answer = []
        metrics = {}
        first_reply = None
        while True:
            p = await self.receive(seq,expected=(0x90,0x91,0x92,0x93))
            if p[0] == 0x93:
                if len(p)!=4: raise RuntimeError("Malformed stage notification")
                self.stage({3:"prefill",5:"generating",7:"reply_transfer"}.get(p[2],"processing"))
                continue
            if p[0] == 0x92:
                if len(p)!=16: raise RuntimeError("Malformed timing metrics")
                prefill,decode_us,first=struct.unpack_from("<III",p,4)
                metrics.update(device_prefill_us=prefill,device_decode_us=decode_us,device_first_token_us=first)
                continue
            if p[0] == 0x90:
                if first_reply is None: first_reply=time.perf_counter(); self.stage("reply_transfer")
                if p[2] != len(answer) or len(p) != p[3]+4:
                    raise RuntimeError("Device answer offset/length mismatch")
                answer.extend(p[4:])
            elif p[0] == 0x91:
                if len(p) not in (14,20) or len(answer) != p[2]:
                    raise RuntimeError("Device DONE length mismatch")
                compute, wall = struct.unpack_from("<II", p, 4)
                result = {"answer": decode(answer), "answer_tokens": answer, "input_tokens": list(tokens),
                        "capped": bool(p[3]), "device_compute_us": compute,
                        "device_wall_us": wall, "recurrent_steps": int.from_bytes(p[12:14], "little"),
                        "ble_total_ms": (time.perf_counter()-start)*1000,
                        "execution": "device_raw", "model_tag": self.info["model_tag"],
                        "clock_mhz": self.info["clock_mhz"]}
                if len(p)==20:
                    free,painted,bss_offset=struct.unpack_from('<HHH',p,14)
                    result.update(stack_canary_untouched_bytes=free,
                                  stack_canary_painted_bytes=painted,
                                  stack_canary_begin_sram_offset=bss_offset,
                                  main_stack_peak_conservative_upper_bound_bytes=65536-bss_offset-free)
                done_at=time.perf_counter()
                confirmed=False
                if self.info.get("capabilities",0) & 0x02:
                    self.stage("confirming")
                    await self.exchange(bytes([8,seq]),0x88)
                    confirmed=True
                end=time.perf_counter()
                result.update(metrics)
                result.update(delivery_confirmed=confirmed,stop_reason="output_limit" if result["capped"] else "end_token",model_match=True,
                              transport=dict(self.transport),timings_ms={"input_transfer":(input_end-start)*1000,"first_reply":None if first_reply is None else (first_reply-start)*1000,"reply_transfer":None if first_reply is None else (done_at-first_reply)*1000,"confirmation":(end-done_at)*1000,"total":(end-start)*1000},
                              decode_tokens_per_second=(len(answer)*1e6/metrics["device_decode_us"]) if metrics.get("device_decode_us") else None)
                self.transport=None
                self.stage("confirmed")
                result["stages"]=list(self.stage_history)
                return result
            else:
                raise RuntimeError(f"Unexpected inference packet {p.hex()}")

    async def infer(self, source):
        start = time.perf_counter()
        result = await self.infer_tokens(prompt_ids(source))
        result["source_characters"] = len(source)
        result["source_lines"] = len(source.strip("\r\n").splitlines())
        result["client_total_ms"] = (time.perf_counter()-start)*1000
        return result


async def main(args):
    async with ThermoReplyBLE(args.address,known_address=args.known_address) as device:
        if args.info:
            print(json.dumps(device.info, indent=2))
            return
        if args.code is not None:
            result = await device.infer(args.code)
            print(json.dumps({"device":device.info,**result}, indent=2) if args.json else result["answer"])
            return
        print("Connected:",json.dumps(device.info))
        print("Enter Python code. Blank line submits; :quit exits.")
        lines = []
        while True:
            line = await asyncio.to_thread(input, "... " if lines else "Code: ")
            if line == ":quit":
                return
            if line.strip():
                lines.append(line)
            elif lines:
                try:
                    print((await device.infer("\n".join(lines)))["answer"])
                except (ValueError, DeviceError) as error:
                    print(error)
                lines.clear()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--address", required=True, help="BLE MAC of the target thermometer")
    parser.add_argument("--info", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--known-address",action="store_true",help="Connect to a previously discovered Windows public MAC without waiting for advertisements")
    parser.add_argument("code", nargs="?")
    asyncio.run(main(parser.parse_args()))
