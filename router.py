from typing import Dict, Optional
from network_device import NetworkDevice
from network_frame import (
    EtherType,
    IPPacket,
    NetworkFrame,
    is_broadcast_ip,
    is_multicast_ip,
    is_same_subnet,
)


class Router(NetworkDevice):
    """
    OSI Katman 3 (Network Layer) Ag Cihazi: Router.
    Not: Routing table henuz eklenmemistir; Router yalnizca kendisine dogrudan
    bagli arayuzlerin alt aglari (directly connected subnets) arasinda paket iletir
    ve broadcast domain'lerini izole eder.
    """

    def __init__(self, name: str, port_count: int = 4):
        super().__init__(name, "ROUTER")
        self.dhcp_services: Dict[str, object] = {}
        self.dns_service = None

        for _ in range(port_count):
            iface = self.create_network_interface("ETHERNET")
            iface.is_dhcp_enabled = False

    def configure_interface(
            self,
            interface_name: str,
            ip_address: str,
            subnet_mask: str = "255.255.255.0",
            dns_server_address: Optional[str] = None,
    ) -> bool:
        iface = self.get_interface(interface_name)
        if iface is None:
            return False
        iface.configure_network(
            ip_address=ip_address,
            subnet_mask=subnet_mask,
            gateway_address=None,
            is_dhcp_enabled=False,
            dhcp_server_address=None,
            dns_server_address=dns_server_address,
        )
        return True

    def enable_dhcp(
            self,
            interface_name: str,
            start_ip: str,
            end_ip: str,
            dns_server_ip: Optional[str] = None,
    ) -> bool:
        from dhcp import DHCPService

        iface = self.get_interface(interface_name)
        if iface is None or not iface.ip_address:
            return False
        self.dhcp_services[interface_name] = DHCPService(
            subnet_mask=iface.subnet_mask,
            start_ip=start_ip,
            end_ip=end_ip,
            gateway_ip=iface.ip_address,
            dns_server_ip=dns_server_ip,
            server_ip=iface.ip_address,
        )
        return True

    def enable_dns(self, records: Optional[Dict[str, str]] = None):
        from dns import DNSService
        self.dns_service = DNSService(records=records)

    def _is_own_ip(self, ip_address: str) -> bool:
        return any(
            iface.ip_address == ip_address
            for iface in self.get_all_interfaces()
        )

    def _find_connected_egress_interface(self, dst_ip: str):
        """Routing table olmadan dogrudan bagli alt ag eslesmesi ile cikis arayuzunu bulur."""
        for iface in self.get_all_interfaces():
            if not iface.oper_up or iface.peer is None or not iface.ip_address:
                continue
            if is_same_subnet(iface.ip_address, dst_ip, iface.subnet_mask):
                return iface
        return None

    def _handle_router_dhcp(self, ingress_interface, ip_packet: IPPacket):
        from dhcp import DHCPMessage, build_dhcp_broadcast_frame

        service = self.dhcp_services.get(ingress_interface.name)
        if service is None or not isinstance(ip_packet.payload, DHCPMessage):
            return
        reply = service.handle_message(ip_packet.payload, ingress_interface.ip_address)
        if reply is not None:
            reply_frame = build_dhcp_broadcast_frame(
                src_mac=ingress_interface.mac_address,
                src_ip=ingress_interface.ip_address,
                dhcp_msg=reply,
            )
            self.send_frame(ingress_interface, reply_frame)

    def _handle_router_dns(self, ingress_interface, ip_packet: IPPacket):
        from dns import DNSMessage

        if self.dns_service is None or not isinstance(ip_packet.payload, DNSMessage):
            return
        if ip_packet.payload.query_type == "QUERY":
            reply = self.dns_service.handle_message(ip_packet.payload)
            if reply is not None:
                self.send_ip_packet(
                    dst_ip=ip_packet.src_ip,
                    payload=reply,
                    protocol="DNS",
                    interface=ingress_interface,
                )

    def _forward_ip_packet(self, ingress_interface, ip_packet: IPPacket):
        if ip_packet.ttl <= 1:
            self.log(f"TTL doldu, paket dusuruldu: {ip_packet}")
            self.emit_packet_event("DROPPED", ingress_interface, f"TTL doldu, paket dusuruldu: {ip_packet}")
            return

        if is_broadcast_ip(ip_packet.dst_ip, ingress_interface.subnet_mask, ingress_interface.ip_address):
            # Router broadcast domain'i ayirir; L3 broadcast ileri iletilmez
            self.emit_packet_event(
                "DROPPED",
                ingress_interface,
                f"Router broadcast izolasyonu: {ip_packet.dst_ip} diger alt aglara gecirilmedi",
            )
            return

        if is_multicast_ip(ip_packet.dst_ip):
            # Basitlestirilmis modelde multicast alt aglar arasi yonlendirilmez
            self.emit_packet_event(
                "DROPPED",
                ingress_interface,
                f"Router multicast alt aglar arasi yonlendirilmedi: {ip_packet.dst_ip}",
            )
            return

        egress_iface = self._find_connected_egress_interface(ip_packet.dst_ip)
        if egress_iface is None:
            self.log(f"Dogrudan bagli alt ag bulunamadi (routing table yok): {ip_packet.dst_ip}")
            self.emit_packet_event(
                "DROPPED",
                ingress_interface,
                f"Dogrudan bagli alt ag yok (routing table yok): {ip_packet.dst_ip}",
            )
            return

        forwarded_pkt = IPPacket(
            src_ip=ip_packet.src_ip,
            dst_ip=ip_packet.dst_ip,
            protocol=ip_packet.protocol,
            payload=ip_packet.payload,
            ttl=ip_packet.ttl - 1,
        )

        dst_mac = self.lookup_arp(ip_packet.dst_ip)
        if dst_mac is not None:
            fwd_frame = self.create_frame(
                src_mac=egress_iface.mac_address,
                dst_mac=dst_mac,
                ether_type=EtherType.IPV4,
                payload=forwarded_pkt,
            )
            self.send_frame(egress_iface, fwd_frame)
        else:
            self.pending_arp_packets.setdefault(ip_packet.dst_ip, []).append((egress_iface, forwarded_pkt))
            self.emit_packet_event("QUEUED", egress_iface, f"Router ARP bekliyor ({ip_packet.dst_ip}) -> {forwarded_pkt}")
            self.send_arp_request(egress_iface, ip_packet.dst_ip)

    def receive_frame(self, ingress_interface, frame: NetworkFrame):
        if not ingress_interface.accepts_frame(frame):
            self.emit_packet_event("DROPPED", ingress_interface, f"Router NIC filtreledi: {frame}", frame=frame)
            return

        self.received_frames.append((ingress_interface.name, frame))
        self.log(f"{ingress_interface.name} <- {frame}")

        if frame.ether_type == EtherType.ARP:
            self._handle_arp_frame(ingress_interface, frame.payload)
            return

        if frame.ether_type != EtherType.IPV4 or not isinstance(frame.payload, IPPacket):
            self.emit_packet_event("DROPPED", ingress_interface, f"Router L2/IPv4 disi cerceveyi aldi/atildi: {frame}", frame=frame)
            return

        ip_packet = frame.payload

        # 1. Yerel DHCP servisi
        if ip_packet.protocol == "DHCP" and ingress_interface.name in self.dhcp_services:
            self._handle_router_dhcp(ingress_interface, ip_packet)
            return

        # 2. Router'in kendi IP adresine gelen paket
        if self._is_own_ip(ip_packet.dst_ip):
            if ip_packet.protocol == "DNS" and self.dns_service is not None:
                self._handle_router_dns(ingress_interface, ip_packet)
            else:
                self.received_packets.append(ip_packet)
                self.emit_packet_event("DELIVERED", ingress_interface, f"Router'a teslim alindi: {ip_packet}")
            return

        # 3. Diger dogrudan bagli alt aga iletim
        self._forward_ip_packet(ingress_interface, ip_packet)
