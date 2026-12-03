"""Native BLE implementation of pvvx's LYWSD03MMC registration/login flow.

Protocol reference: the locally pinned TelinkMiFlasher.html, enc_10/enc_19
handlers, startRegister, deriveTheKey and do_login_generate. This tool talks
directly to the explicitly selected peripheral; no browser or cloud is used.
Registration changes the device's Mi binding, as the web flasher does.
Secrets and transaction logs stay in --state-dir (default .private/MAC).
Firmware upload is opt-in. Protocol implementation adapted from pvvx, see
docs/Third-Party.md. Tested on Windows with LYWSD03MMC B1.4 / stock 0130.
"""
import argparse
import asyncio
import binascii
from datetime import datetime, timezone, timedelta
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import struct
import time

from bleak import BleakClient, BleakScanner
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESCCM
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from windows_ble import known_client

ROOT = Path(__file__).resolve().parents[1]
TARGET = None
ENC10 = "00000010-0000-1000-8000-00805f9b34fb"
ENC19 = "00000019-0000-1000-8000-00805f9b34fb"
OTA = "00010203-0405-0607-0809-0a0b0c0d2b12"
KEYFILE = None
STATE = None


def stamp():
    return datetime.now(timezone(timedelta(hours=3))).isoformat()


def hkdf(key, info, salt=None):
    return HKDF(algorithm=hashes.SHA256(), length=64, salt=salt, info=info).derive(key)


class MiSession:
    def __init__(self, client):
        self.client = client
        self.queue = asyncio.Queue()
        self.state = 0
        self.mode = "register"
        self.activated = False
        self.peer_id = ""
        self.new_id = ""
        self.peer_public = ""
        self.keys = {}
        self.events = []
        self.verified_hmac = False

    async def send(self, hexdata, uuid=ENC19):
        await self.client.write_gatt_char(uuid, bytes.fromhex(hexdata), response=False)

    def note(self, message):
        self.events.append({"at": stamp(), "event": message})
        print(message, flush=True)

    def generate(self):
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.public = self.private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)[1:].hex()

    def save_keys(self, status):
        KEYFILE.parent.mkdir(parents=True, exist_ok=True)
        # Preserve earlier credentials for restoration investigations.
        if KEYFILE.exists():
            old = KEYFILE.read_bytes()
            digest = hashlib.sha256(old).hexdigest()[:12]
            previous = KEYFILE.with_name(f"mijia-session-{digest}.json")
            if not previous.exists():
                previous.write_bytes(old)
        KEYFILE.write_text(json.dumps({**self.keys, "at": stamp(), "address": TARGET,
                                      "status": status}, indent=2) + "\n",
                           encoding="utf-8")

    async def start_register(self):
        self.generate()
        self.state = 1
        await self.send("15000000", ENC10)
        await self.send("000000030400")

    async def derive_setup(self):
        pub = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), bytes.fromhex("04" + self.peer_public))
        key = hkdf(self.private.exchange(ec.ECDH(), pub), b"mible-setup-info")
        self.keys = {"device_id_raw": self.new_id,
                     "token": key[:12].hex(), "bindkey": key[12:28].hex()}
        self.encrypted_id = AESCCM(key[28:44], tag_length=4).encrypt(
            bytes.fromhex("101112131415161718191a1b"), bytes.fromhex(self.new_id), b"devID").hex()
        self.save_keys("derived_registration_pending")
        await self.send("000000000200")

    def derive_login(self):
        salt = self.random + self.peer_random
        reverse = self.peer_random + self.random
        key = hkdf(bytes.fromhex(self.keys["token"]), b"mible-login-info", salt)
        self.expected = hmac.digest(key[:16], reverse, "sha256").hex()
        self.proof = hmac.digest(key[16:32], salt, "sha256").hex()

    async def start_login(self):
        self.mode = "login"
        self.state = 0
        self.random = secrets.token_bytes(16)
        self.note("Starting local Mi login")
        await self.send("24000000", ENC10)
        await self.send("0000000b0100")

    async def handle(self, source, value):
        if source == ENC10:
            if value == "11000000":
                self.save_keys("registered")
                self.note("Registration successful; credentials saved locally")
                await self.start_login()
            elif value == "21000000":
                if not self.verified_hmac:
                    raise RuntimeError("Login success arrived without validated device HMAC")
                self.save_keys("login_verified")
                self.note("Login successful; device HMAC verified")
                return True
            elif value in ("12000000", "14000000", "22000000", "23000000", "e0000000", "e1000000", "e3000000"):
                raise RuntimeError("Mi authentication rejected: " + value)
            elif value == "e2000000":
                raise RuntimeError("Device reports an existing login; reconnect before continuing")
            return False

        if value.startswith("000004"):
            await self.send("000005" + value[6:])
            if value[6:8] == "01":
                await asyncio.sleep(0.25)
                await self.start_login()
            return False

        if self.mode == "register":
            if value.startswith("0000020001000000"):
                self.new_id = value[16:]
                await self.send("00000100")
                await asyncio.sleep(0.25)
                await self.start_register()
            elif value == "000000000100":
                self.activated = False
                await self.send("00000101")
            elif value == "000000000200":
                self.activated = True
                await self.send("00000101")
            elif self.activated and self.state == 0 and value.startswith("0100"):
                self.peer_id = value[4:]
            elif self.activated and self.state == 0 and value.startswith("0200"):
                self.peer_id += value[4:]
                self.new_id = self.peer_id[8:]
                await self.send("00000100")
                await asyncio.sleep(0.25)
                await self.start_register()
            elif value == "010001000000":
                await self.send("00000100")
                await asyncio.sleep(0.25)
                await self.start_register()
            elif self.state == 1 and value == "00000101":
                self.state = 2
                for i in range(4):
                    await self.send(struct.pack("<H", i + 1).hex() + self.public[i*36:(i+1)*36])
            elif value == "000000030400":
                await self.send("00000101")
            elif self.state == 2 and value[:4] in ("0100", "0200", "0300", "0400"):
                if value.startswith("0100"):
                    self.peer_public = value[4:]
                else:
                    self.peer_public += value[4:]
                if value.startswith("0400"):
                    await self.send("00000100")
                    await self.derive_setup()
            elif self.state == 2 and value == "00000101":
                self.state = 3
                for i in range(2):
                    await self.send(struct.pack("<H", i+1).hex() + self.encrypted_id[i*36:(i+1)*36])
            elif self.state == 3 and value == "00000100":
                self.state = 0
                await self.send("13000000", ENC10)
            elif value == "000001050100":
                raise TimeoutError("Device registration timeout")
        else:
            if self.state == 0 and value == "00000101":
                self.state = 1
                await self.send("0100" + self.random.hex())
            elif self.state == 1 and value == "0000000d0100":
                self.state = 2
                await self.send("00000101")
            elif self.state == 1 and value.startswith("0000020d"):
                self.state = 12
                self.peer_random = bytes.fromhex(value[8:])
                self.derive_login()
                await self.send("00000300")
            elif self.state == 2 and value.startswith("0100"):
                self.state = 3
                self.peer_random = bytes.fromhex(value[4:])
                self.derive_login()
                await self.send("00000100")
            elif self.state == 3 and value == "0000000c0200":
                self.state = 4
                await self.send("00000101")
            elif self.state == 12 and value.startswith("0000020c"):
                self.state = 13
                self.peer_proof = value[8:]
                await self.send("00000300")
                self.check_proof()
                await self.send("0000000a0100")
            elif self.state == 4 and value.startswith("0100"):
                self.state = 5
                self.peer_proof = value[4:]
            elif self.state == 5 and value.startswith("0200"):
                self.state = 6
                self.peer_proof += value[4:]
                self.check_proof()
                await self.send("00000100")
                await self.send("0000000a0200")
            elif self.state == 6 and value == "00000101":
                self.state = 7
                for i in range(2):
                    await self.send(struct.pack("<H", i+1).hex() + self.proof[i*36:(i+1)*36])
            elif self.state == 13 and value == "00000101":
                self.state = 14
                await self.send("0100" + self.proof)
            elif self.state == 14 and value == "00000100":
                self.state = 0
        return False

    def check_proof(self):
        if not hmac.compare_digest(self.expected, self.peer_proof):
            raise RuntimeError("Device HMAC mismatch; refusing OTA")
        self.verified_hmac = True

    async def authenticate(self, register=False):
        await self.client.start_notify(ENC10, lambda _, d: self.queue.put_nowait((ENC10, bytes(d).hex())))
        await self.client.start_notify(ENC19, lambda _, d: self.queue.put_nowait((ENC19, bytes(d).hex())))
        if register:
            self.generate()
            self.note("Starting local Mi registration (binding changes)")
            await self.send("a2000000", ENC10)
        else:
            self.keys = json.loads(KEYFILE.read_text(encoding="utf-8"))
            await self.start_login()
        async with asyncio.timeout(50):
            while True:
                source, value = await self.queue.get()
                # Log only control prefixes, never credentials/random/proof payloads.
                self.events.append({"at": stamp(), "source": source[4:8],
                                    "bytes": len(value)//2, "state": self.state,
                                    "control": value if len(value) <= 12 else value[:8]+"..."})
                if await self.handle(source, value):
                    return


def crc16(data):
    crc = 0xffff
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ (0xa001 if crc & 1 else 0)
    return crc


def validate_firmware(path):
    data = path.read_bytes()
    if not 1024 <= len(data) < 0x20000:
        raise ValueError("Firmware must fit the standard <128 KiB OTA image")
    if data[8:12] != b"KNLT" or int.from_bytes(data[24:28], "little") != len(data):
        raise ValueError("Telink header/size mismatch")
    if (binascii.crc32(data[:-4]) ^ 0xffffffff) != int.from_bytes(data[-4:], "little"):
        raise ValueError("Firmware CRC mismatch")
    return data


async def upload(client, path, record, before_start=None, after_start=None):
    data = validate_firmware(path)
    record["image"] = {"filename": path.name, "bytes": len(data),
                       "sha256": hashlib.sha256(data).hexdigest()}
    print("Uploading", path.name, len(data), "bytes", flush=True)
    speed = client.services.get_characteristic("ebe0ccb7-7a0a-4b0c-8a1a-6ff2997da3a6")
    if speed:
        # Same temporary connection-interval request as upstream updateBegin().
        await client.write_gatt_char(speed, bytes.fromhex("1e0000"), response=True)
        await asyncio.sleep(.5)
    if before_start:
        await before_start()
    await client.write_gatt_char(OTA, bytes.fromhex("00ff"), response=False)
    await client.write_gatt_char(OTA, bytes.fromhex("01ff"), response=False)
    await asyncio.sleep(.3)
    if after_start:
        await after_start()
    padded = data + b"\xff" * (-len(data) % 16)
    count = len(padded) // 16
    start = time.perf_counter()
    for i in range(count):
        packet = struct.pack("<H", i) + padded[i*16:(i+1)*16]
        await client.write_gatt_char(OTA, packet+struct.pack("<H", crc16(packet)), response=False)
        if (i+1) % 8 == 0:
            status = bytes(await client.read_gatt_char(OTA, use_cached=False))
            if status and status[0] != 0:
                raise RuntimeError(f"OTA rejected block {i}: status {status.hex()}")
        if (i+1) % 256 == 0:
            print(f"OTA {i+1}/{count} ({(i+1)*100//count}%)", flush=True)
    record["transfer_seconds"] = round(time.perf_counter()-start, 3)
    record["blocks_sent"] = count
    record["end_marker_attempted"] = True
    try:
        await client.write_gatt_char(OTA, bytes.fromhex("02ff")+struct.pack("<HH", count-1, ~(count-1)&0xffff), response=False)
        record["end_marker_sent"] = True
    except Exception as e:
        record["end_marker_error"] = repr(e)
    record["post_flash_verified"] = False
    print("Transfer finished; new firmware MUST be verified by a fresh connection", flush=True)
    await asyncio.sleep(2)


async def main(args):
    global TARGET,KEYFILE,STATE
    TARGET=args.address.upper()
    STATE=(args.state_dir or ROOT/".private"/TARGET.replace(":","-")).resolve()
    STATE.mkdir(parents=True,exist_ok=True)
    KEYFILE=STATE/"mijia-session.json"
    if args.flash:
        validate_firmware(args.flash)
    record = {"started_at": stamp(), "address": TARGET,
              "registration_requested": args.register, "flash_requested": bool(args.flash)}
    session = None
    try:
        if args.known_address:
            client = known_client(TARGET)
            record["connection_method"] = "known_public_MAC_uncached_GATT"
        else:
            dev = await BleakScanner.find_device_by_address(TARGET, timeout=60)
            if not dev:
                raise RuntimeError("A is not advertising")
            client = BleakClient(dev, timeout=25, winrt={"use_cached_services": False})
        async with client:
            record["hardware"] = bytes(await client.read_gatt_char("00002a27-0000-1000-8000-00805f9b34fb")).decode().rstrip("\x00")
            record["firmware_before"] = bytes(await client.read_gatt_char("00002a26-0000-1000-8000-00805f9b34fb")).decode().rstrip("\x00")
            if record["hardware"] != "B1.4" or record["firmware_before"] != "1.0.0_0130":
                raise RuntimeError("Native Mi activation tool requires A/B1.4 stock 0130")
            print("Verified A:", record["hardware"], record["firmware_before"], flush=True)
            if args.flash:
                measurement = asyncio.get_running_loop().create_future()
                def received(_, data):
                    if len(data) == 5 and not measurement.done():
                        measurement.set_result(bytes(data))
                sensor = "ebe0ccc1-7a0a-4b0c-8a1a-6ff2997da3a6"
                await client.start_notify(sensor, received)
                live = await asyncio.wait_for(measurement, 12)
                await client.stop_notify(sensor)
                record["battery_mv_before"] = int.from_bytes(live[3:5], "little")
                print("Live battery:", record["battery_mv_before"], "mV", flush=True)
                if record["battery_mv_before"] < 2600:
                    raise RuntimeError("Battery below this session's conservative 2600 mV write gate")
            session = MiSession(client)
            await session.authenticate(register=args.register)
            record["login_verified"] = session.verified_hmac
            if args.flash:
                await upload(client, args.flash, record)
            record["status"] = "session_finished"
    except Exception as error:
        record["status"] = "error"
        record["error"] = repr(error)
        print("ERROR", repr(error), flush=True)
    finally:
        record["finished_at"] = stamp()
        if session:
            record["authentication_events"] = session.events
        out = STATE/"records"/f"{args.label}.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(record, indent=2)+"\n",encoding="utf-8")
        print("Saved", out, flush=True)
    if record["status"] == "error":
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", action="store_true", help="Change Mi binding through local registration")
    parser.add_argument("--flash", type=Path, help="Explicitly upload a validated Telink image after authentication")
    parser.add_argument("--label", required=True)
    parser.add_argument("--address",required=True)
    parser.add_argument("--state-dir",type=Path)
    parser.add_argument("--known-address", action="store_true")
    asyncio.run(main(parser.parse_args()))
