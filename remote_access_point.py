from typing import Dict, Set
import mac
from network_device import NetworkDevice
from network_frame import EtherType, NetworkFrame


class RemoteAccessPoint(NetworkDevice):
    """
    OSI Katman 2 Kablosuz Erisim Noktasi (Remote Access Point).
    WLAN arayuzlerindeki kablosuz istemciler ile ETHERNET uplink portlari
    arasinda Layer 2 kopruleme (bridging) yapar.
    """

    def __init__(
            self,
            name: str,
            ssid: str = "SimWiFi",
            ethernet_ports: int = 2,
            wlan_ports: int = 8,
    ):
        super().__init__(name, "REMOTE_ACCESS_POINT")
        self.ssid = ssid
        self.mac_table: Dict[bytes, object] = {}
        self.multicast_table: Dict[bytes, Set[object]] = {}
        self.associated_clients: Set[bytes] = set()

        for _ in range(ethernet_ports):
            iface = self.create_network_interface("ETHERNET")
            iface.is_dhcp_enabled = False
        for _ in range(wlan_ports):
            iface = self.create_network_interface("WLAN")
            iface.is_dhcp_enabled = False

    def _flood(self, ingress_interface, frame: NetworkFrame):
        for port in self.get_all_interfaces():
            if port is ingress_interface:
                continue
            if port.oper_up and port.peer is not None:
                self.send_frame(port, frame)

    def _handle_igmp(self, ingress_interface, frame: NetworkFrame) -> bool:
        if not isinstance(frame.payload, tuple) or len(frame.payload) < 2:
            return False
        action, multicast_ip = frame.payload[0], frame.payload[1]
        mcast_mac = mac.ip_to_multicast_mac(multicast_ip)
        if action == "JOIN":
            self.multicast_table.setdefault(mcast_mac, set()).add(ingress_interface)
            self.emit_packet_event("MULTICAST", ingress_interface, f"AP IGMP JOIN ({self.ssid}): {ingress_interface.name} -> {multicast_ip}", frame=frame)
            self.log(f"IGMP JOIN ({self.ssid}): {ingress_interface.name} -> {multicast_ip}")
            return True
        elif action == "LEAVE":
            if mcast_mac in self.multicast_table:
                self.multicast_table[mcast_mac].discard(ingress_interface)
                self.emit_packet_event("MULTICAST", ingress_interface, f"AP IGMP LEAVE ({self.ssid}): {ingress_interface.name} -> {multicast_ip}", frame=frame)
                return len(self.multicast_table[mcast_mac]) == 0
        return False

    def receive_frame(self, ingress_interface, frame: NetworkFrame):
        if not ingress_interface.oper_up:
            return
        self.received_frames.append((ingress_interface.name, frame))
        self.log(f"{ingress_interface.name} <- {frame}")

        # MAC ogrenme ve WLAN istemci iliskilendirme
        if mac.is_unicast_mac(frame.src_mac):
            self.mac_table[frame.src_mac] = ingress_interface
            if ingress_interface.interface_type == "WLAN":
                self.associated_clients.add(frame.src_mac)

        if frame.ether_type == EtherType.IGMP:
            if self._handle_igmp(ingress_interface, frame):
                self._flood(ingress_interface, frame)
            return

        if mac.is_broadcast_mac(frame.dst_mac):
            self._flood(ingress_interface, frame)
            return

        if mac.is_multicast_mac(frame.dst_mac):
            subscribers = self.multicast_table.get(frame.dst_mac)
            if subscribers is not None:
                for port in list(subscribers):
                    if not port.oper_up or port.peer is None:
                        subscribers.discard(port)
                    elif port is not ingress_interface:
                        self.send_frame(port, frame)
            else:
                self._flood(ingress_interface, frame)
            return

        out_port = self.mac_table.get(frame.dst_mac)
        if out_port is not None and out_port.oper_up and out_port.peer is not None:
            if out_port is not ingress_interface:
                self.send_frame(out_port, frame)
        else:
            if out_port is not None:
                self.mac_table.pop(frame.dst_mac, None)
            self._flood(ingress_interface, frame)


AccessPoint = RemoteAccessPoint
