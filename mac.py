import secrets

generated = set()

BROADCAST_MAC = bytes.fromhex('FF FF FF FF FF FF')
ZERO_MAC = bytes(6)


def generate_mac() -> bytes:
    while True:
        # 6 byte (48 bit) rastgele MAC adresi
        mac = bytearray(secrets.token_bytes(6))

        # Locally administered (bit 1 = 1) ve unicast (bit 0 = 0) adres
        mac[0] = (mac[0] | 0x02) & 0xFE

        mac_bytes = bytes(mac)

        if mac_bytes not in generated:
            generated.add(mac_bytes)
            return mac_bytes


def bytes_to_mac(mac_bytes: bytes) -> str:
    return ":".join(f"{byte:02X}" for byte in mac_bytes)


def mac_to_bytes(mac_str: str) -> bytes:
    cleaned = mac_str.replace(":", "").replace("-", "")
    if len(cleaned) != 12:
        raise ValueError(f"Gecersiz MAC adresi: {mac_str}")
    return bytes.fromhex(cleaned)


def is_broadcast_mac(mac_bytes: bytes) -> bool:
    return mac_bytes == BROADCAST_MAC


def is_multicast_mac(mac_bytes: bytes) -> bool:
    return len(mac_bytes) == 6 and not is_broadcast_mac(mac_bytes) and bool(mac_bytes[0] & 0x01)


def is_unicast_mac(mac_bytes: bytes) -> bool:
    return len(mac_bytes) == 6 and not (mac_bytes[0] & 0x01)


def ip_to_multicast_mac(ip_address: str) -> bytes:
    """IPv4 multicast adresini standart IEEE 802 multicast MAC adresine (01:00:5E:xx:xx:xx) donusturur."""
    octets = [int(part) for part in ip_address.split(".")]
    if len(octets) != 4:
        raise ValueError(f"Gecersiz IPv4 adresi: {ip_address}")
    return bytes([0x01, 0x00, 0x5E, octets[1] & 0x7F, octets[2], octets[3]])
