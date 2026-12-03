from dataclasses import dataclass
import mac
from network_frame import EtherType, NetworkFrame


@dataclass
class ARPPacket:
    """OSI Katman 2/3 arasi ARP (Address Resolution Protocol) paketi."""
    operation: str  # 'REQUEST' veya 'REPLY'
    sender_mac: bytes
    sender_ip: str
    target_mac: bytes
    target_ip: str

    def __str__(self) -> str:
        s_mac = mac.bytes_to_mac(self.sender_mac)
        t_mac = mac.bytes_to_mac(self.target_mac)
        return (
            f"ARP({self.operation}: {self.sender_ip} [{s_mac}] -> "
            f"{self.target_ip} [{t_mac}])"
        )


def build_arp_request(sender_mac: bytes, sender_ip: str, target_ip: str) -> NetworkFrame:
    """Hedef IP icin Broadcast ARP Request cercevesi olusturur."""
    arp = ARPPacket(
        operation="REQUEST",
        sender_mac=sender_mac,
        sender_ip=sender_ip,
        target_mac=mac.ZERO_MAC,
        target_ip=target_ip,
    )
    return NetworkFrame(
        src_mac=sender_mac,
        dst_mac=mac.BROADCAST_MAC,
        ether_type=EtherType.ARP,
        payload=arp,
    )


def build_arp_reply(
    sender_mac: bytes,
    sender_ip: str,
    target_mac: bytes,
    target_ip: str,
) -> NetworkFrame:
    """ARP Request'e karsilik Unicast ARP Reply cercevesi olusturur."""
    arp = ARPPacket(
        operation="REPLY",
        sender_mac=sender_mac,
        sender_ip=sender_ip,
        target_mac=target_mac,
        target_ip=target_ip,
    )
    return NetworkFrame(
        src_mac=sender_mac,
        dst_mac=target_mac,
        ether_type=EtherType.ARP,
        payload=arp,
    )
