from dataclasses import dataclass
import random
from typing import Dict, Optional
from network_device import NetworkDevice
from network_frame import IPPacket


@dataclass
class DNSMessage:
    """Basitlestirilmis DNS (Domain Name System) sorgu ve yanit mesaji."""
    query_type: str  # 'QUERY' veya 'RESPONSE'
    domain_name: str
    transaction_id: int
    record_type: str = "A"
    resolved_ip: Optional[str] = None
    found: bool = False

    def __str__(self) -> str:
        if self.query_type == "QUERY":
            return f"DNS(QUERY {self.record_type} {self.domain_name}, xid={self.transaction_id})"
        status = self.resolved_ip if self.found else "NXDOMAIN"
        return f"DNS(RESPONSE {self.domain_name} -> {status}, xid={self.transaction_id})"


class DNSService:
    """Alan adi - IP eslesmelerini tutan ve DNS sorgularini yanitlayan servis."""

    def __init__(self, records: Optional[Dict[str, str]] = None):
        self.records: Dict[str, str] = {}
        if records:
            for domain, ip in records.items():
                self.add_record(domain, ip)

    def add_record(self, domain_name: str, ip_address: str):
        self.records[domain_name.lower().strip(".")] = ip_address

    def remove_record(self, domain_name: str):
        self.records.pop(domain_name.lower().strip("."), None)

    def resolve(self, domain_name: str) -> Optional[str]:
        return self.records.get(domain_name.lower().strip("."))

    def handle_message(self, msg: DNSMessage) -> Optional[DNSMessage]:
        if msg.query_type != "QUERY":
            return None
        resolved = self.resolve(msg.domain_name)
        return DNSMessage(
            query_type="RESPONSE",
            domain_name=msg.domain_name,
            transaction_id=msg.transaction_id,
            record_type=msg.record_type,
            resolved_ip=resolved,
            found=resolved is not None,
        )


def generate_dns_xid() -> int:
    return random.randint(1000, 999999)


class DNSServer(NetworkDevice):
    """Ag uzerindeki alan adi cozumleme isteklerini yanitlayan DNS Sunucu cihazi."""

    def __init__(
            self,
            name: str,
            ip_address: str = "192.168.1.3",
            subnet_mask: str = "255.255.255.0",
            gateway_ip: Optional[str] = None,
            records: Optional[Dict[str, str]] = None,
    ):
        super().__init__(name, "DNS_SERVER")
        self.create_network_interface("ETHERNET")
        eth0 = self.get_interface("eth0")
        eth0.configure_network(
            ip_address=ip_address,
            subnet_mask=subnet_mask,
            gateway_address=gateway_ip,
            is_dhcp_enabled=False,
            dhcp_server_address=None,
            dns_server_address=ip_address,
        )
        self.dns_service = DNSService(records=records)

    def add_record(self, domain_name: str, ip_address: str):
        self.dns_service.add_record(domain_name, ip_address)

    def _handle_dns_packet(self, interface, ip_packet: IPPacket):
        dns_msg = ip_packet.payload
        if not isinstance(dns_msg, DNSMessage):
            return
        if dns_msg.query_type == "QUERY":
            reply = self.dns_service.handle_message(dns_msg)
            if reply is not None:
                self.emit_packet_event(
                    "DNS",
                    interface,
                    f"DNS Sunucu yanitladi: {dns_msg.domain_name} -> {reply.resolved_ip if reply.found else 'NXDOMAIN'}",
                )
                self.log(f"{interface.name} <- {dns_msg} | -> {reply}")
                self.send_ip_packet(
                    dst_ip=ip_packet.src_ip,
                    payload=reply,
                    protocol="DNS",
                    interface=interface,
                )
        else:
            super()._handle_dns_packet(interface, ip_packet)
