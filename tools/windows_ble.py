"""Pinned Bleak 3.1 Windows known-address connection helper.

WinRT can connect to an already discovered public MAC even when no fresh
advertisement is delivered to the scanning callback. GATT services and values
are still read uncached. No invented advertisement or cached value is used.
"""
from bleak import BleakClient


def known_client(address, timeout=25):
    client = BleakClient(address, timeout=timeout,
                         winrt={"use_cached_services": False, "address_type": "public"})
    # Mirrors the address that BleakClientWinRT.connect obtains from RawAdvData.
    # Supported here only for the pinned WinRT backend/version.
    if type(client._backend).__module__ != "bleak.backends.winrt.client":
        raise RuntimeError("Known-address helper requires Bleak's Windows WinRT backend")
    client._backend._device_info = int(address.replace(":", ""), 16)
    return client
