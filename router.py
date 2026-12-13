import ipaddress
from dataclasses import dataclass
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
@dataclass
class RouterEntry(): 
    network: str 
    subnet_mask:str 
    interface_name:str
    next_hop :Optional[str]=None
    metric: float = 0 
    protocol: str= "STATIC"
    def get_network(self)->ipaddress.IPv4Network:
        return ipaddress.IPv4Network(f"{self.network}/{self.subnet_mask}", strict=False)
    def matches(self ,dst_ip: str)-> bool:
        return ipaddress.IPv4Address(dst_ip) in self.get_network() 


class Router(NetworkDevice):
    """
    OSI Katman 3 (Network Layer) Ag Cihazi: Router.
    Yonlendirme tablosu (routing_table) uzerinden dogrudan bagli ve cok atlamali
    (multi-hop) alt aglar arasinda IP paketi iletir, broadcast domain'lerini izole eder.
    """

    def __init__(self, name: str, port_count: int = 4):
        super().__init__(name, "ROUTER")
        self.dhcp_services: Dict[str, object] = {}
        self.dns_service = None
        self.routing_table=[]
        
        for _ in range(port_count):
            iface = self.create_network_interface("ETHERNET")
            iface.is_dhcp_enabled = False
    def update_connected_route(
        self,
        interface_name :str,
        ip_address :Optional[str],
        subnet_mask: Optional[str]
    ):
        for i in list(self.routing_table):
            if interface_name == i.interface_name and i.protocol == "CONNECTED":
                self.routing_table.remove(i)
        if not ip_address or not subnet_mask:
            return
        NetworkAddres=ipaddress.IPv4Network(f"{ip_address}/{subnet_mask}", strict=False)
        NetworkAddres=str(NetworkAddres.network_address)
        self.routing_table.append(
            RouterEntry(
                network=NetworkAddres,
                subnet_mask=subnet_mask,
                interface_name=interface_name,
                next_hop=None,
                metric=0,
                protocol="CONNECTED",
            )
        )
    def add_route(
        self,
        network: str,
        subnet_mask: str,
        interface_name: str,
        next_hop: Optional[str] = None,
        metric: float = 1,
        protocol: str = "STATIC",
    ):
        """Yonlendirme tablosuna statik veya algoritma tarafindan hesaplanan rota ekler."""
        network_address = str(
            ipaddress.IPv4Network(f"{network}/{subnet_mask}", strict=False).network_address
        )
        for entry in list(self.routing_table):
            if (
                entry.network == network_address
                and entry.subnet_mask == subnet_mask
                and entry.protocol == protocol
            ):
                self.routing_table.remove(entry)
        self.routing_table.append(
            RouterEntry(
                network=network_address,
                subnet_mask=subnet_mask,
                interface_name=interface_name,
                next_hop=next_hop,
                metric=metric,
                protocol=protocol,
            )
        )

    def clear_routes(self, protocol: Optional[str] = None):
        """Belirli bir protokole ait veya dogrudan bagli (CONNECTED) disindaki rotalari temizler."""
        for entry in list(self.routing_table):
            if protocol is not None:
                if entry.protocol == protocol:
                    self.routing_table.remove(entry)
            else:
                if entry.protocol != "CONNECTED":
                    self.routing_table.remove(entry)

    def print_routing_table(self):
        print(self.name)
        for i in list(self.routing_table):
            print(f"NetworkAdress: {i.network} / {i.subnet_mask} / {i.interface_name} / {i.next_hop} / {i.metric} / {i.protocol}")


    def lookup_route(self, dst_ip: str):
        best = None
        for i in list(self.routing_table):
            port = self.get_interface(i.interface_name)
            if port is None or not port.oper_up or port.peer is None or not port.peer.oper_up:
                continue
            if not i.matches(dst_ip):
                continue
            if best is None:
                best = i
            elif i.get_network().prefixlen > best.get_network().prefixlen:
                best = i
            elif i.get_network().prefixlen == best.get_network().prefixlen and i.metric < best.metric:
                best = i
        return best
                    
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
        self.update_connected_route(interface_name, ip_address, subnet_mask)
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

    def disable_dhcp(self, interface_name: str) -> bool:
        removed = self.dhcp_services.pop(interface_name, None)
        return removed is not None

    def enable_dns(self, records: Optional[Dict[str, str]] = None):
        from dns import DNSService
        if self.dns_service is None:
            self.dns_service = DNSService(records=records)
        elif records:
            for domain, ip in records.items():
                self.dns_service.add_record(domain, ip)

    def disable_dns(self) -> bool:
        if self.dns_service is None:
            return False
        self.dns_service = None
        return True

    def add_dns_record(self, domain_name: str, ip_address: str) -> bool:
        if self.dns_service is None:
            return False
        self.dns_service.add_record(domain_name, ip_address)
        return True

    def remove_dns_record(self, domain_name: str) -> bool:
        if self.dns_service is None:
            return False
        self.dns_service.remove_record(domain_name)
        return True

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
            self.emit_packet_event(
                "DHCP",
                ingress_interface,
                f"Router DHCP islendi: {ip_packet.payload.message_type} -> {reply.message_type} ({reply.offered_ip})",
            )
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
                self.emit_packet_event(
                    "DNS",
                    ingress_interface,
                    f"Router DNS yanitladi: {ip_packet.payload.domain_name} -> {reply.resolved_ip if reply.found else 'NXDOMAIN'}",
                )
                self.send_ip_packet(
                    dst_ip=ip_packet.src_ip,
                    payload=reply,
                    protocol="DNS",
                    src_ip=ip_packet.dst_ip,
                )

    def send_ip_packet(
            self,
            dst_ip: str,
            payload,
            protocol: str = "DATA",
            interface=None,
            src_ip: Optional[str] = None,
            ttl: int = 64,
    ) -> bool:
        if is_broadcast_ip(dst_ip, getattr(interface, "subnet_mask", None), getattr(interface, "ip_address", None)) or is_multicast_ip(dst_ip):
            return super().send_ip_packet(
                dst_ip=dst_ip,
                payload=payload,
                protocol=protocol,
                interface=interface,
                src_ip=src_ip,
                ttl=ttl,
            )

        if (
            interface is not None
            and interface.oper_up
            and interface.peer is not None
            and interface.ip_address
            and is_same_subnet(interface.ip_address, dst_ip, interface.subnet_mask)
        ):
            egress_iface = interface
            arp_ip = dst_ip
        else:
            route = self.lookup_route(dst_ip)
            if route is None:
                self.emit_packet_event("DROPPED", interface, f"Router gonderiminde uygun rota yok ({dst_ip})")
                return False
            egress_iface = self.get_interface(route.interface_name)
            if egress_iface is None or not egress_iface.oper_up or egress_iface.peer is None:
                self.emit_packet_event("DROPPED", egress_iface, f"Cikis arayuzu aktif degil ({dst_ip})")
                return False
            arp_ip = route.next_hop if route.next_hop is not None else dst_ip

        effective_src_ip = src_ip if src_ip is not None else egress_iface.ip_address
        if effective_src_ip is None:
            self.emit_packet_event("DROPPED", egress_iface, f"Kaynak IP tanimsiz ({dst_ip})")
            return False

        if is_broadcast_ip(dst_ip, egress_iface.subnet_mask, egress_iface.ip_address):
            return super().send_ip_packet(
                dst_ip=dst_ip,
                payload=payload,
                protocol=protocol,
                interface=egress_iface,
                src_ip=effective_src_ip,
                ttl=ttl,
            )

        ip_pkt = IPPacket(
            src_ip=effective_src_ip,
            dst_ip=dst_ip,
            protocol=protocol,
            payload=payload,
            ttl=ttl,
        )
        return self._send_or_queue_arp(egress_iface, arp_ip, ip_pkt, queue_prefix="Router ARP bekliyor")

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

        route = self.lookup_route(ip_packet.dst_ip)
        if route is None:
            self.log(f"Routing table'da uygun rota bulunamadi: {ip_packet.dst_ip}")
            self.emit_packet_event(
                "DROPPED",
                ingress_interface,
                f"Routing table'da uygun rota yok: {ip_packet.dst_ip}",
            )
            return

        egress_iface = self.get_interface(route.interface_name)
        if egress_iface is None or not egress_iface.oper_up or egress_iface.peer is None:
            self.emit_packet_event("DROPPED", egress_iface, f"Cikis arayuzu aktif degil: {ip_packet.dst_ip}")
            return

        if is_broadcast_ip(ip_packet.dst_ip, egress_iface.subnet_mask, egress_iface.ip_address):
            self.emit_packet_event(
                "DROPPED",
                ingress_interface,
                f"Router broadcast izolasyonu: {ip_packet.dst_ip} diger alt aglara gecirilmedi",
            )
            return

        forwarded_pkt = IPPacket(
            src_ip=ip_packet.src_ip,
            dst_ip=ip_packet.dst_ip,
            protocol=ip_packet.protocol,
            payload=ip_packet.payload,
            ttl=ip_packet.ttl - 1,
        )

        arp_ip = route.next_hop if route.next_hop is not None else ip_packet.dst_ip
        self._send_or_queue_arp(egress_iface, arp_ip, forwarded_pkt, queue_prefix="Router ARP bekliyor")

    def receive_frame(self, ingress_interface, frame: NetworkFrame):
        if not ingress_interface.oper_up:
            return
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
