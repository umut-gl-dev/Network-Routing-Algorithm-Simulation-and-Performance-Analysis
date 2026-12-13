import os
from typing import Any, Dict, List, Optional
import ipaddress
import mac
import arp
from ethernet_interface import EthernetInterface
from wlan_interface import WLANInterface
from network_frame import (
    EtherType,
    IPPacket,
    NetworkFrame,
    is_broadcast_ip,
    is_multicast_ip,
    is_same_subnet,
)


def create_payload(length: int) -> bytes:
    """Belirtilen uzunlukta rastgele veri uretir."""
    return os.urandom(length)


def _is_ipv4_address(value: str) -> bool:
    try:
        ipaddress.IPv4Address(value)
        return True
    except ValueError:
        return False


class NetworkDevice:
    def __init__(self, name=None, device_type=None):
        self.name = name
        self.device_type = device_type

        self.network_interfaces: Dict[str, list] = {
            'ETHERNET': [],
            'WLAN': [],
        }

        self.connection = False
        self.linked_devices = {}

        self.arp_table = {
            'IPv4': [],
            'MAC': [],
        }
        self.pending_arp_packets: Dict[str, List[tuple]] = {}
        self.dns_cache: Dict[str, str] = {}
        self.pending_dns_packets: Dict[str, List[tuple]] = {}
        self._pending_dns_xids: Dict[str, set] = {}
        self._pending_dhcp_xids: Dict[int, Any] = {}
        self._dhcp_requested_xids: set = set()

        self.received_frames: List[tuple] = []
        self.received_packets: List[Any] = []
        self.frame_observers: List[Any] = []
        self.packet_observers: List[Any] = []
        self.verbose = False
        self.active = True

        self.on_start()

    def add_frame_observer(self, callback):
        if callback not in self.frame_observers:
            self.frame_observers.append(callback)

    def add_packet_observer(self, callback):
        if callback not in self.packet_observers:
            self.packet_observers.append(callback)

    def emit_packet_event(self, event_type: str, interface, detail: str, frame=None):
        for observer in self.packet_observers:
            observer(self, interface, event_type, detail, frame)

    def log(self, message: str):
        if self.verbose:
            print(f"[{self.device_type}:{self.name}] {message}")

    def create_network_interface(self, interface_type):
        interfaces = self.network_interfaces.get(interface_type)

        if interfaces is None:
            return None

        prefix = 'eth' if interface_type == 'ETHERNET' else 'wlan'
        interface_cls = (
            EthernetInterface if interface_type == 'ETHERNET'
            else WLANInterface
        )

        new_interface = interface_cls(f'{prefix}{len(interfaces)}', device=self)
        if self.active:
            new_interface.enable()
        interfaces.append(new_interface)
        return new_interface

    def create_frame(
            self,
            src_mac: bytes,
            dst_mac: bytes,
            ether_type: str = EtherType.RAW,
            payload: Any = None,
            transmission_type: Optional[str] = None,
    ) -> NetworkFrame:
        return NetworkFrame(
            src_mac=src_mac,
            dst_mac=dst_mac,
            ether_type=ether_type,
            payload=payload,
            transmission_type=transmission_type,
        )

    def send_frame(self, interface, frame: NetworkFrame) -> bool:
        if interface is None or frame is None:
            return False
        sent = interface.send(frame)
        if sent:
            self.log(f"{interface.name} -> {frame}")
            for observer in self.frame_observers:
                observer(self, interface, interface.peer.device, interface.peer, frame)
        else:
            self.emit_packet_event("DROPPED", interface, f"Arayuz aktif/bagli degil, frame gonderilemedi: {frame}", frame=frame)
        return sent

    def configure_static(
            self,
            ip_address: str,
            subnet_mask: str = "255.255.255.0",
            gateway_address: Optional[str] = None,
            dns_server_address: Optional[str] = None,
            interface_name: Optional[str] = None,
    ):
        iface = (
            self.get_interface(interface_name)
            if interface_name
            else (self.get_primary_interface() or (self.get_all_interfaces()[0] if self.get_all_interfaces() else None))
        )
        if iface is None:
            return False
        iface.configure_network(
            ip_address=ip_address,
            subnet_mask=subnet_mask,
            gateway_address=gateway_address,
            is_dhcp_enabled=False,
            dhcp_server_address=None,
            dns_server_address=dns_server_address,
        )
        return True

    def get_interface(self, name):
        for interfaces in self.network_interfaces.values():
            for interface in interfaces:
                if interface.name == name:
                    return interface
        return None

    def get_all_interfaces(self) -> list:
        result = []
        for interfaces in self.network_interfaces.values():
            result.extend(interfaces)
        return result

    def get_primary_interface(self, preferred_type: Optional[str] = None):
        candidates = (
            self.network_interfaces.get(preferred_type, [])
            if preferred_type else self.get_all_interfaces()
        )
        connected = [iface for iface in candidates if iface.oper_up and iface.peer is not None]
        for iface in connected:
            if iface.ip_address is not None:
                return iface
        return connected[0] if connected else None

    def activate_all(self):
        self.active = True
        for interfaces in self.network_interfaces.values():
            for interface in interfaces:
                interface.enable()

    def activate_interface(self, name):
        interface = self.get_interface(name)
        if interface:
            interface.enable()

    def deactivate_all(self):
        self.active = False
        for interfaces in self.network_interfaces.values():
            for interface in interfaces:
                interface.disable()

    def deactivate_interface(self, name):
        interface = self.get_interface(name)
        if interface:
            interface.disable()

    def ipconfig(self):
        print(f"=== {self.name} ({self.device_type}) ===")
        for interfaces in self.network_interfaces.values():
            for interface in interfaces:
                print(interface)

    def connect_to(
            self,
            other,
            interface_type: Optional[str] = None,
            auto_dhcp: bool = True,
            cable_type: str = "CAT6",
            distance: float = 10,
    ):
        if interface_type is not None:
            types_to_try = [interface_type]
        elif (
            (self.device_type == 'CLIENT' and other.device_type == 'REMOTE_ACCESS_POINT')
            or (self.device_type == 'REMOTE_ACCESS_POINT' and other.device_type == 'CLIENT')
        ):
            types_to_try = ['WLAN', 'ETHERNET']
        else:
            types_to_try = list(self.network_interfaces.keys())

        for itype in types_to_try:
            interfaces = self.network_interfaces.get(itype, [])
            other_interfaces = other.network_interfaces.get(itype, [])
            for interface in interfaces:
                if interface.link_up:
                    continue

                for other_interface in other_interfaces:
                    if other_interface.link_up:
                        continue

                    interface.connect_to(other_interface, cable_type=cable_type, distance=distance)

                    self.linked_devices[interface] = other_interface
                    other.linked_devices[other_interface] = interface

                    self.update_connection_state(interface, auto_dhcp=auto_dhcp)
                    other.update_connection_state(other_interface, auto_dhcp=auto_dhcp)

                    return True

        return False

    def check_mac_address(self, address):
        return any(
            interface.mac_address == address
            for interfaces in self.network_interfaces.values()
            for interface in interfaces
        )

    def disconnect_from(self, other):
        for interface, other_interface in list(self.linked_devices.items()):
            if other_interface in other.linked_devices:
                interface.disconnect()
                other_interface.disconnect()

                del self.linked_devices[interface]
                del other.linked_devices[other_interface]

                self.update_connection_state()
                other.update_connection_state()

                return True

        return False

    def update_connection_state(self, connected_interface=None, auto_dhcp: bool = True):
        self.connection = bool(self.linked_devices)

        if (
            auto_dhcp
            and connected_interface is not None
            and connected_interface.link_up
            and connected_interface.is_dhcp_enabled
            and connected_interface.ip_address is None
        ):
            self.dhcp_discover(connected_interface)

    # --- ARP Tablosu ve Protokolu ---
    def update_arp_table(self, ip_address: str, mac_address: bytes):
        if not ip_address or not mac_address or mac_address == mac.ZERO_MAC:
            return
        if ip_address in self.arp_table['IPv4']:
            idx = self.arp_table['IPv4'].index(ip_address)
            self.arp_table['MAC'][idx] = mac_address
        else:
            self.arp_table['IPv4'].append(ip_address)
            self.arp_table['MAC'].append(mac_address)

    def lookup_arp(self, ip_address: str) -> Optional[bytes]:
        if ip_address in self.arp_table['IPv4']:
            idx = self.arp_table['IPv4'].index(ip_address)
            return self.arp_table['MAC'][idx]
        return None

    def send_arp_request(self, interface, target_ip: str) -> bool:
        if interface is None or not interface.ip_address:
            return False
        frame = arp.build_arp_request(interface.mac_address, interface.ip_address, target_ip)
        return self.send_frame(interface, frame)

    def resolve_arp(self, target_ip: str, interface=None) -> Optional[bytes]:
        cached = self.lookup_arp(target_ip)
        if cached is not None:
            return cached
        iface = interface or self.get_primary_interface()
        if iface:
            self.send_arp_request(iface, target_ip)
        return None

    def _flush_pending_arp(self, resolved_ip: str, resolved_mac: bytes):
        queued = self.pending_arp_packets.pop(resolved_ip, [])
        for iface, ip_packet in queued:
            frame = self.create_frame(
                src_mac=iface.mac_address,
                dst_mac=resolved_mac,
                ether_type=EtherType.IPV4,
                payload=ip_packet,
            )
            self.send_frame(iface, frame)

    def _handle_arp_frame(self, interface, arp_pkt: arp.ARPPacket):
        if not isinstance(arp_pkt, arp.ARPPacket):
            return
        if arp_pkt.sender_ip and arp_pkt.sender_ip != "0.0.0.0":
            self.update_arp_table(arp_pkt.sender_ip, arp_pkt.sender_mac)
            self.emit_packet_event(
                "ARP",
                interface,
                f"ARP ogrenildi: {arp_pkt.sender_ip} -> {mac.bytes_to_mac(arp_pkt.sender_mac)}",
            )
            self._flush_pending_arp(arp_pkt.sender_ip, arp_pkt.sender_mac)

        if arp_pkt.operation == "REQUEST" and interface.ip_address == arp_pkt.target_ip:
            reply = arp.build_arp_reply(
                sender_mac=interface.mac_address,
                sender_ip=interface.ip_address,
                target_mac=arp_pkt.sender_mac,
                target_ip=arp_pkt.sender_ip,
            )
            self.send_frame(interface, reply)

    # --- Layer 2 / Layer 3 Gonderim Yardimcilari (Unicast / Multicast / Broadcast) ---
    def send_raw_frame(
            self,
            dst_mac: bytes,
            payload: Any,
            interface=None,
            ether_type: str = EtherType.RAW,
    ) -> bool:
        iface = interface or self.get_primary_interface()
        if iface is None:
            return False
        frame = self.create_frame(
            src_mac=iface.mac_address,
            dst_mac=dst_mac,
            ether_type=ether_type,
            payload=payload,
        )
        return self.send_frame(iface, frame)

    def send_broadcast_frame(self, payload: Any, interface=None, ether_type: str = EtherType.RAW) -> bool:
        return self.send_raw_frame(mac.BROADCAST_MAC, payload, interface=interface, ether_type=ether_type)

    def send_multicast_frame(
            self,
            multicast_mac: bytes,
            payload: Any,
            interface=None,
            ether_type: str = EtherType.RAW,
    ) -> bool:
        if not mac.is_multicast_mac(multicast_mac):
            raise ValueError("Gecersiz multicast MAC adresi.")
        return self.send_raw_frame(multicast_mac, payload, interface=interface, ether_type=ether_type)

    def join_multicast_group(self, multicast_ip: str, interface=None) -> bool:
        if not is_multicast_ip(multicast_ip):
            raise ValueError(f"Gecersiz multicast IPv4 adresi: {multicast_ip}")
        iface = interface or self.get_primary_interface()
        if iface is None:
            return False
        mcast_mac = mac.ip_to_multicast_mac(multicast_ip)
        iface.join_multicast(multicast_ip=multicast_ip, multicast_mac=mcast_mac)
        # L2 Switch / AP'lerin multicast grubunu ogrenebilmesi icin basit IGMP bildirimi
        igmp_frame = self.create_frame(
            src_mac=iface.mac_address,
            dst_mac=mcast_mac,
            ether_type=EtherType.IGMP,
            payload=("JOIN", multicast_ip),
        )
        self.send_frame(iface, igmp_frame)
        return True

    def leave_multicast_group(self, multicast_ip: str, interface=None) -> bool:
        iface = interface or self.get_primary_interface()
        if iface is None:
            return False
        mcast_mac = mac.ip_to_multicast_mac(multicast_ip)
        iface.leave_multicast(multicast_ip=multicast_ip, multicast_mac=mcast_mac)
        igmp_frame = self.create_frame(
            src_mac=iface.mac_address,
            dst_mac=mcast_mac,
            ether_type=EtherType.IGMP,
            payload=("LEAVE", multicast_ip),
        )
        self.send_frame(iface, igmp_frame)
        return True

    def _send_or_queue_arp(
            self,
            iface,
            next_hop_ip: str,
            ip_pkt: IPPacket,
            queue_prefix: str = "ARP bekleniyor",
    ) -> bool:
        dst_mac = self.lookup_arp(next_hop_ip)
        if dst_mac is not None:
            frame = self.create_frame(
                src_mac=iface.mac_address,
                dst_mac=dst_mac,
                ether_type=EtherType.IPV4,
                payload=ip_pkt,
            )
            return self.send_frame(iface, frame)

        already_pending = next_hop_ip in self.pending_arp_packets
        self.pending_arp_packets.setdefault(next_hop_ip, []).append((iface, ip_pkt))
        self.emit_packet_event("QUEUED", iface, f"{queue_prefix} ({next_hop_ip}) -> {ip_pkt}")
        if not already_pending:
            self.send_arp_request(iface, next_hop_ip)
        return True

    def send_ip_packet(
            self,
            dst_ip: str,
            payload: Any,
            protocol: str = "DATA",
            interface=None,
            src_ip: Optional[str] = None,
            ttl: int = 64,
    ) -> bool:
        iface = interface or self.get_primary_interface()
        if iface is None or not iface.oper_up or iface.peer is None:
            self.emit_packet_event("DROPPED", iface, f"Arayuz bagli degil, IP paketi gonderilemedi ({dst_ip})")
            return False

        effective_src_ip = src_ip if src_ip is not None else iface.ip_address
        if effective_src_ip is None:
            self.emit_packet_event("DROPPED", iface, f"Kaynak IP henuz atanmamis, paket gonderilemedi ({dst_ip})")
            return False

        ip_pkt = IPPacket(
            src_ip=effective_src_ip,
            dst_ip=dst_ip,
            protocol=protocol,
            payload=payload,
            ttl=ttl,
        )

        # Broadcast
        if is_broadcast_ip(dst_ip, iface.subnet_mask, iface.ip_address):
            frame = self.create_frame(
                src_mac=iface.mac_address,
                dst_mac=mac.BROADCAST_MAC,
                ether_type=EtherType.IPV4,
                payload=ip_pkt,
            )
            return self.send_frame(iface, frame)

        # Multicast
        if is_multicast_ip(dst_ip):
            frame = self.create_frame(
                src_mac=iface.mac_address,
                dst_mac=mac.ip_to_multicast_mac(dst_ip),
                ether_type=EtherType.IPV4,
                payload=ip_pkt,
            )
            return self.send_frame(iface, frame)

        # Unicast: Ayni subnette mi yoksa default gateway uzerinden mi?
        subnet_anchor_ip = iface.ip_address or effective_src_ip
        if is_same_subnet(subnet_anchor_ip, dst_ip, iface.subnet_mask):
            next_hop_ip = dst_ip
        elif iface.gateway_address:
            next_hop_ip = iface.gateway_address
        else:
            self.log(f"{dst_ip} adresine erisim icin gateway tanimli degil.")
            self.emit_packet_event("DROPPED", iface, f"{dst_ip} icin Default Gateway tanimli degil")
            return False

        return self._send_or_queue_arp(iface, next_hop_ip, ip_pkt)

    def send_unicast(self, dst_ip_or_domain: str, payload: Any, protocol: str = "DATA", interface=None) -> bool:
        if _is_ipv4_address(dst_ip_or_domain):
            return self.send_ip_packet(dst_ip_or_domain, payload, protocol=protocol, interface=interface)
        return self.send_to_domain(dst_ip_or_domain, payload, protocol=protocol, interface=interface)

    def send_multicast(self, multicast_ip: str, payload: Any, protocol: str = "DATA", interface=None) -> bool:
        if not is_multicast_ip(multicast_ip):
            raise ValueError(f"Gecersiz multicast IPv4 adresi: {multicast_ip}")
        return self.send_ip_packet(multicast_ip, payload, protocol=protocol, interface=interface)

    def send_broadcast(self, payload: Any, protocol: str = "DATA", interface=None, subnet_broadcast: bool = False) -> bool:
        iface = interface or self.get_primary_interface()
        if iface is None:
            return False
        dst_ip = "255.255.255.255"
        if subnet_broadcast and iface.ip_address and iface.subnet_mask:
            net = ipaddress.IPv4Network(f"{iface.ip_address}/{iface.subnet_mask}", strict=False)
            dst_ip = str(net.broadcast_address)
        return self.send_ip_packet(dst_ip, payload, protocol=protocol, interface=iface)

    # --- DHCP Istemci Mantigi ---
    def dhcp_discover(self, interface=None) -> bool:
        from dhcp import DHCPMessage, build_dhcp_broadcast_frame, generate_transaction_id

        target_iface = interface
        if target_iface is None:
            for iface in self.get_all_interfaces():
                if iface.oper_up and iface.peer is not None and iface.is_dhcp_enabled:
                    target_iface = iface
                    break
        if target_iface is None or not target_iface.oper_up or target_iface.peer is None:
            return False

        xid = generate_transaction_id()
        self._pending_dhcp_xids[xid] = target_iface
        discover_msg = DHCPMessage(
            message_type="DISCOVER",
            client_mac=target_iface.mac_address,
            transaction_id=xid,
        )
        frame = build_dhcp_broadcast_frame(
            src_mac=target_iface.mac_address,
            src_ip="0.0.0.0",
            dhcp_msg=discover_msg,
        )
        return self.send_frame(target_iface, frame)

    def _handle_dhcp_packet(self, interface, ip_packet: IPPacket):
        from dhcp import DHCPMessage, build_dhcp_broadcast_frame

        msg = ip_packet.payload
        if not isinstance(msg, DHCPMessage):
            return
        if msg.client_mac != interface.mac_address:
            return
        if msg.transaction_id not in self._pending_dhcp_xids:
            return

        if msg.message_type == "OFFER":
            if msg.transaction_id in self._dhcp_requested_xids:
                return
            self._dhcp_requested_xids.add(msg.transaction_id)
            req_msg = DHCPMessage(
                message_type="REQUEST",
                client_mac=interface.mac_address,
                transaction_id=msg.transaction_id,
                offered_ip=msg.offered_ip,
                server_ip=msg.server_ip,
            )
            frame = build_dhcp_broadcast_frame(
                src_mac=interface.mac_address,
                src_ip="0.0.0.0",
                dhcp_msg=req_msg,
            )
            self.send_frame(interface, frame)

        elif msg.message_type == "ACK":
            self._pending_dhcp_xids.pop(msg.transaction_id, None)
            self._dhcp_requested_xids.discard(msg.transaction_id)
            interface.configure_network(
                ip_address=msg.offered_ip,
                subnet_mask=msg.subnet_mask,
                gateway_address=msg.gateway_ip,
                is_dhcp_enabled=True,
                dhcp_server_address=msg.server_ip,
                dns_server_address=msg.dns_server_ip,
            )
            self.emit_packet_event(
                "DHCP",
                interface,
                f"DHCP ACK alindi -> IP={msg.offered_ip}, Mask={msg.subnet_mask}, GW={msg.gateway_ip}, DNS={msg.dns_server_ip}",
            )
            self.log(
                f"DHCP tamamlandi ({interface.name}): IP={msg.offered_ip}, "
                f"GW={msg.gateway_ip}, DNS={msg.dns_server_ip}"
            )

        elif msg.message_type == "NAK":
            self._pending_dhcp_xids.pop(msg.transaction_id, None)
            self._dhcp_requested_xids.discard(msg.transaction_id)
            self.emit_packet_event(
                "DROPPED",
                interface,
                f"DHCP NAK alindi (xid={msg.transaction_id}, server={msg.server_ip})",
            )
            self.log(f"DHCP NAK alindi ({interface.name}, xid={msg.transaction_id})")

    # --- DNS Istemci Mantigi ---
    def _send_dns_query(self, key: str, iface) -> bool:
        from dns import DNSMessage, generate_dns_xid

        xid = generate_dns_xid()
        self._pending_dns_xids.setdefault(key, set()).add(xid)
        query = DNSMessage(
            query_type="QUERY",
            domain_name=key,
            transaction_id=xid,
        )
        sent = self.send_ip_packet(
            dst_ip=iface.dns_server_address,
            payload=query,
            protocol="DNS",
            interface=iface,
        )
        if not sent:
            pending_xids = self._pending_dns_xids.get(key)
            if pending_xids is not None:
                pending_xids.discard(xid)
                if not pending_xids:
                    self._pending_dns_xids.pop(key, None)
        return sent

    def resolve_dns(self, domain_name: str, interface=None) -> Optional[str]:
        key = domain_name.lower().strip(".")
        if key in self.dns_cache:
            return self.dns_cache[key]

        iface = interface or self.get_primary_interface()
        if iface is None or not iface.dns_server_address:
            self.log(f"DNS sunucu adresi tanimli degil ({domain_name}).")
            return None

        self._send_dns_query(key, iface)
        return None

    def send_to_domain(self, domain_name: str, payload: Any, protocol: str = "DATA", interface=None) -> bool:
        key = domain_name.lower().strip(".")
        if key in self.dns_cache:
            return self.send_ip_packet(
                self.dns_cache[key],
                payload,
                protocol=protocol,
                interface=interface,
            )

        iface = interface or self.get_primary_interface()
        if iface is None or not iface.dns_server_address:
            self.emit_packet_event("DROPPED", iface, f"DNS sunucu adresi tanimsiz ({domain_name})")
            return False

        self.pending_dns_packets.setdefault(key, []).append((iface, payload, protocol))
        self.emit_packet_event("QUEUED", iface, f"DNS yaniti bekleniyor ({key}) -> {payload}")
        if not self._send_dns_query(key, iface):
            self.pending_dns_packets.pop(key, None)
            return False
        return True

    def _handle_dns_packet(self, interface, ip_packet: IPPacket):
        from dns import DNSMessage

        msg = ip_packet.payload
        if not isinstance(msg, DNSMessage):
            return
        if msg.query_type == "RESPONSE":
            key = msg.domain_name.lower().strip(".")
            expected_xids = self._pending_dns_xids.get(key)
            if expected_xids is not None:
                if msg.transaction_id not in expected_xids:
                    return
                self._pending_dns_xids.pop(key, None)
            if msg.found and msg.resolved_ip:
                self.dns_cache[key] = msg.resolved_ip
                self.emit_packet_event("DNS", interface, f"DNS cozumledi: {key} -> {msg.resolved_ip}")
                queued = self.pending_dns_packets.pop(key, [])
                for iface, payload, protocol in queued:
                    self.send_ip_packet(
                        dst_ip=msg.resolved_ip,
                        payload=payload,
                        protocol=protocol,
                        interface=iface,
                    )
            else:
                self.pending_dns_packets.pop(key, None)
                self.emit_packet_event("DROPPED", interface, f"DNS cozumlenemedi (NXDOMAIN): {msg.domain_name}")
                self.log(f"DNS cozumlenemedi: {msg.domain_name}")

    # --- IP ve Cerceve Isleme ---
    def _is_packet_for_interface(self, interface, ip_packet: IPPacket) -> bool:
        if is_broadcast_ip(ip_packet.dst_ip, interface.subnet_mask, interface.ip_address):
            return True
        if ip_packet.dst_ip in interface.multicast_ips:
            return True
        if interface.ip_address and ip_packet.dst_ip == interface.ip_address:
            return True
        return False

    def _handle_ip_packet(self, interface, ip_packet: IPPacket):
        if not isinstance(ip_packet, IPPacket):
            return
        if not self._is_packet_for_interface(interface, ip_packet):
            self.emit_packet_event("DROPPED", interface, f"Hedef IP eslesmedi ({ip_packet.dst_ip})")
            return

        if ip_packet.protocol == "DHCP":
            self._handle_dhcp_packet(interface, ip_packet)
        elif ip_packet.protocol == "DNS":
            self._handle_dns_packet(interface, ip_packet)
        else:
            self.received_packets.append(ip_packet)
            self.emit_packet_event("DELIVERED", interface, f"Paket teslim alindi: {ip_packet}")

    def receive_frame(self, interface, frame: NetworkFrame):
        if not interface.oper_up:
            return
        if not interface.accepts_frame(frame):
            self.emit_packet_event(
                "DROPPED",
                interface,
                f"NIC filtreledi ({frame.transmission_type} | dst={mac.bytes_to_mac(frame.dst_mac)})",
                frame=frame,
            )
            return

        self.received_frames.append((interface.name, frame))
        self.log(f"{interface.name} <- {frame}")

        if frame.ether_type == EtherType.ARP:
            self._handle_arp_frame(interface, frame.payload)
        elif frame.ether_type == EtherType.IPV4:
            self._handle_ip_packet(interface, frame.payload)
        elif frame.ether_type == EtherType.RAW:
            self.received_packets.append(frame.payload)
            self.emit_packet_event("DELIVERED", interface, f"RAW cerceve teslim alindi: {frame.payload}", frame=frame)

    def on_start(self):
        self.activate_all()

    def on_update(self) -> int:
        processed = 0
        for interface in self.get_all_interfaces():
            pending_count = interface.inbox.qsize()
            for _ in range(pending_count):
                frame = interface.inbox.get()
                self.receive_frame(interface, frame)
                processed += 1
        return processed
