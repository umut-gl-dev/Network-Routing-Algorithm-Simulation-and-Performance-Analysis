from dataclasses import dataclass
import ipaddress
import random
from typing import Dict, Optional
import mac
from network_device import NetworkDevice
from network_frame import EtherType, IPPacket, NetworkFrame


@dataclass
class DHCPMessage:
    """Basitlestirilmis DHCP (DORA: Discover, Offer, Request, Ack) mesaji."""
    message_type: str  # 'DISCOVER', 'OFFER', 'REQUEST', 'ACK', 'NAK'
    client_mac: bytes
    transaction_id: int
    offered_ip: Optional[str] = None
    subnet_mask: Optional[str] = None
    gateway_ip: Optional[str] = None
    dns_server_ip: Optional[str] = None
    server_ip: Optional[str] = None

    def __str__(self) -> str:
        c_mac = mac.bytes_to_mac(self.client_mac)
        return (
            f"DHCP({self.message_type}, xid={self.transaction_id}, "
            f"client={c_mac}, ip={self.offered_ip})"
        )


class DHCPService:
    """IP havuzu ve kira (lease) yonetimi yapan yeniden kullanilabilir DHCP servisi."""

    def __init__(
            self,
            subnet_mask: str = "255.255.255.0",
            start_ip: str = "192.168.1.10",
            end_ip: str = "192.168.1.100",
            gateway_ip: Optional[str] = None,
            dns_server_ip: Optional[str] = None,
            server_ip: Optional[str] = None,
    ):
        self.subnet_mask = subnet_mask
        self.start_ip = ipaddress.IPv4Address(start_ip)
        self.end_ip = ipaddress.IPv4Address(end_ip)
        self.gateway_ip = gateway_ip
        self.dns_server_ip = dns_server_ip
        self.server_ip = server_ip

        self.leases: Dict[bytes, str] = {}      # client_mac -> ip_str
        self.offered: Dict[bytes, str] = {}     # client_mac -> temp offered ip_str

    def _reserved_ips(self) -> set:
        reserved = set(self.leases.values()) | set(self.offered.values())
        for ip in (self.gateway_ip, self.dns_server_ip, self.server_ip):
            if ip:
                reserved.add(ip)
        return reserved

    def _allocate_ip(self, client_mac: bytes) -> Optional[str]:
        if client_mac in self.leases:
            return self.leases[client_mac]
        if client_mac in self.offered:
            return self.offered[client_mac]

        reserved = self._reserved_ips()
        current = int(self.start_ip)
        end = int(self.end_ip)
        while current <= end:
            candidate = str(ipaddress.IPv4Address(current))
            if candidate not in reserved:
                self.offered[client_mac] = candidate
                return candidate
            current += 1
        return None

    def handle_message(self, msg: DHCPMessage, server_ip: str) -> Optional[DHCPMessage]:
        """Gelen DHCP mesajina uygun yaniti (OFFER veya ACK/NAK) uretir."""
        effective_server_ip = self.server_ip or server_ip

        if msg.message_type == "DISCOVER":
            offered_ip = self._allocate_ip(msg.client_mac)
            if not offered_ip:
                return DHCPMessage(
                    message_type="NAK",
                    client_mac=msg.client_mac,
                    transaction_id=msg.transaction_id,
                    server_ip=effective_server_ip,
                )
            return DHCPMessage(
                message_type="OFFER",
                client_mac=msg.client_mac,
                transaction_id=msg.transaction_id,
                offered_ip=offered_ip,
                subnet_mask=self.subnet_mask,
                gateway_ip=self.gateway_ip,
                dns_server_ip=self.dns_server_ip,
                server_ip=effective_server_ip,
            )

        if msg.message_type == "REQUEST":
            if msg.server_ip and msg.server_ip != effective_server_ip:
                self.offered.pop(msg.client_mac, None)
                return None

            requested_ip = msg.offered_ip or self._allocate_ip(msg.client_mac)
            if not requested_ip:
                return DHCPMessage(
                    message_type="NAK",
                    client_mac=msg.client_mac,
                    transaction_id=msg.transaction_id,
                    server_ip=effective_server_ip,
                )

            try:
                req_addr = int(ipaddress.IPv4Address(requested_ip))
            except ValueError:
                req_addr = -1

            in_pool = int(self.start_ip) <= req_addr <= int(self.end_ip)
            leased_to_other = any(
                ip == requested_ip and owner_mac != msg.client_mac
                for owner_mac, ip in self.leases.items()
            )
            reserved_special = requested_ip in {
                ip for ip in (self.gateway_ip, self.dns_server_ip, effective_server_ip) if ip
            }
            if not in_pool or leased_to_other or reserved_special:
                self.offered.pop(msg.client_mac, None)
                return DHCPMessage(
                    message_type="NAK",
                    client_mac=msg.client_mac,
                    transaction_id=msg.transaction_id,
                    server_ip=effective_server_ip,
                )

            self.offered.pop(msg.client_mac, None)
            self.leases[msg.client_mac] = requested_ip
            return DHCPMessage(
                message_type="ACK",
                client_mac=msg.client_mac,
                transaction_id=msg.transaction_id,
                offered_ip=requested_ip,
                subnet_mask=self.subnet_mask,
                gateway_ip=self.gateway_ip,
                dns_server_ip=self.dns_server_ip,
                server_ip=effective_server_ip,
            )

        return None


def build_dhcp_broadcast_frame(src_mac: bytes, src_ip: str, dhcp_msg: DHCPMessage) -> NetworkFrame:
    """DHCP mesajini IPv4/Broadcast Frame icine kapsuller."""
    ip_pkt = IPPacket(
        src_ip=src_ip,
        dst_ip="255.255.255.255",
        protocol="DHCP",
        payload=dhcp_msg,
    )
    return NetworkFrame(
        src_mac=src_mac,
        dst_mac=mac.BROADCAST_MAC,
        ether_type=EtherType.IPV4,
        payload=ip_pkt,
    )


def generate_transaction_id() -> int:
    return random.randint(1000, 999999)


class DHCPServer(NetworkDevice):
    """Ag uzerindeki istemcilere dinamik IP dagitan DHCP Sunucu cihazi."""

    def __init__(
            self,
            name: str,
            ip_address: str = "192.168.1.2",
            subnet_mask: str = "255.255.255.0",
            start_ip: str = "192.168.1.10",
            end_ip: str = "192.168.1.100",
            gateway_ip: Optional[str] = None,
            dns_server_ip: Optional[str] = None,
    ):
        super().__init__(name, "DHCP_SERVER")
        self.create_network_interface("ETHERNET")
        eth0 = self.get_interface("eth0")
        eth0.configure_network(
            ip_address=ip_address,
            subnet_mask=subnet_mask,
            gateway_address=gateway_ip,
            is_dhcp_enabled=False,
            dhcp_server_address=ip_address,
            dns_server_address=dns_server_ip,
        )
        self.dhcp_service = DHCPService(
            subnet_mask=subnet_mask,
            start_ip=start_ip,
            end_ip=end_ip,
            gateway_ip=gateway_ip,
            dns_server_ip=dns_server_ip,
            server_ip=ip_address,
        )

    def _handle_dhcp_packet(self, interface, ip_packet: IPPacket):
        dhcp_msg = ip_packet.payload
        if not isinstance(dhcp_msg, DHCPMessage):
            return
        reply = self.dhcp_service.handle_message(dhcp_msg, interface.ip_address)
        if reply is not None:
            self.emit_packet_event("DHCP", interface, f"DHCP Sunucu islendi: {dhcp_msg.message_type} -> {reply.message_type} ({reply.offered_ip})")
            reply_frame = build_dhcp_broadcast_frame(
                src_mac=interface.mac_address,
                src_ip=interface.ip_address,
                dhcp_msg=reply,
            )
            self.send_frame(interface, reply_frame)
            self.log(f"{interface.name} -> {reply}")
