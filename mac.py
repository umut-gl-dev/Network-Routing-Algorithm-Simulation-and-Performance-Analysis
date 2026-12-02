import secrets

generated = set()

def generate_mac():
    while True:
        # 6 byte (48 bit) rastgele MAC adresi
        mac = bytearray(secrets.token_bytes(6))

        # Locally administered ve unicast adres
        mac[0] = (mac[0] | 0x02) & 0xFE0

        mac = bytes(mac)

        if mac not in generated:
            generated.add(mac)
            return mac

def bytes_to_mac(bytes):
    return ":".join(f"{byte:02X}" for byte in bytes)