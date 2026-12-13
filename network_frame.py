from dataclasses import dataclass, field
from typing import Any, Optional
import ipaddress
import mac


class TransmissionType:
    UNICAST = "UNICAST"
    MULTICAST = "MULTICAST"
    BROADCAST = "BROADCAST"


class EtherType:
    IPV4 = "IPv4"
    ARP = "ARP"
    IGMP = "IGMP"
    RAW = "RAW"


def classify_mac_transmission(dst_mac: bytes) -> str:
    """Hedef MAC adresine gore iletim turunu (unicast/multicast/broadcast) belirler."""
    if mac.is_broadcast_mac(dst_mac):
        return TransmissionType.BROADCAST
    if mac.is_multicast_mac(dst_mac):
        return TransmissionType.MULTICAST
    return TransmissionType.UNICAST


def is_same_subnet(ip_a: str, ip_b: str, subnet_mask: str) -> bool:
    """Iki IPv4 adresinin verilen subnet mask altinda ayni agda olup olmadigini kontrol eder."""
    if not ip_a or not ip_b or not subnet_mask:
        return False
    net_a = ipaddress.IPv4Network(f"{ip_a}/{subnet_mask}", strict=False)
    net_b = ipaddress.IPv4Network(f"{ip_b}/{subnet_mask}", strict=False)
    return net_a.network_address == net_b.network_address


def is_broadcast_ip(ip_addr: str, subnet_mask: Optional[str] = None, local_ip: Optional[str] = None) -> bool:
    """IP adresinin sinirli (255.255.255.255) veya alt ag broadcast adresi olup olmadigini kontrol eder."""
    if ip_addr == "255.255.255.255":
        return True
    if subnet_mask and local_ip:
        try:
            net = ipaddress.IPv4Network(f"{local_ip}/{subnet_mask}", strict=False)
            if net.prefixlen < 31:
                return ipaddress.IPv4Address(ip_addr) == net.broadcast_address
        except ValueError:
            return False
    return False


def is_multicast_ip(ip_addr: str) -> bool:
    """IP adresinin 224.0.0.0/4 multicast araliginda olup olmadigini kontrol eder."""
    try:
        return ipaddress.IPv4Address(ip_addr).is_multicast
    except ValueError:
        return False


@dataclass
class IPPacket:
    """OSI Katman 3 (Network Layer) IPv4 paketi."""
    src_ip: str
    dst_ip: str
    protocol: str = "DATA"
    payload: Any = None
    ttl: int = 64

    def __str__(self) -> str:
        return f"IPPacket({self.src_ip} -> {self.dst_ip}, proto={self.protocol}, ttl={self.ttl}, payload={self.payload})"


@dataclass
class NetworkFrame:
    """OSI Katman 2 (Data Link Layer) cercevesi (Frame)."""
    src_mac: bytes
    dst_mac: bytes
    ether_type: str = EtherType.RAW
    payload: Any = None
    transmission_type: Optional[str] = field(default=None)

    def __post_init__(self):
        if self.transmission_type is None:
            self.transmission_type = classify_mac_transmission(self.dst_mac)

    def __str__(self) -> str:
        src = mac.bytes_to_mac(self.src_mac)
        dst = mac.bytes_to_mac(self.dst_mac)
        return (
            f"Frame[{self.transmission_type} | {self.ether_type}] "
            f"{src} -> {dst} | {self.payload}"
        )
