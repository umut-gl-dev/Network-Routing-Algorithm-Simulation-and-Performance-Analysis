import mac
from colorama import Fore, Style, init
from queue import Queue
import cable 
init(autoreset=True)

BROADCAST_MAC = mac.BROADCAST_MAC


class NetworkInterface:
    def __init__(
            self,
            name=None,
            interface_type=None,
            device=None,
    ):
        self.name = name
        self.interface_type = interface_type
        self.device = device
        self.mac_address = mac.generate_mac()
        self.ip_address = None
        self.subnet_mask = None
        self.gateway_address = None
        self.dhcp_server_address = None
        self.dns_server_address = None
        self.is_dhcp_enabled = True

        self.admin_up = False
        self.oper_up = False
        self.link_up = False

        self.peer = None
        self.inbox = Queue()  # frame'leri saklayan kuyruk
        self.multicast_macs = set()
        self.multicast_ips = set()

        self.cable_type = None
        self.distance = 0
        self.cost = 1.0

    def enable(self):
        self.admin_up = True
        self.update_oper_state()

    def disable(self):
        self.admin_up = False
        self.update_oper_state()

    def update_oper_state(self):
        self.oper_up = self.admin_up and self.link_up

    def set_link_state(self, state):
        self.link_up = state
        self.update_oper_state()

    def get_mac_address(self):
        return self.mac_address

    def configure_network(
            self,
            ip_address,
            subnet_mask,
            gateway_address,
            is_dhcp_enabled,
            dhcp_server_address,
            dns_server_address=None,
    ):
        self.ip_address = ip_address
        self.subnet_mask = subnet_mask
        self.gateway_address = gateway_address
        self.is_dhcp_enabled = is_dhcp_enabled
        self.dhcp_server_address = dhcp_server_address
        self.dns_server_address = dns_server_address

    def join_multicast(self, multicast_ip=None, multicast_mac=None):
        if multicast_ip:
            self.multicast_ips.add(multicast_ip)
            self.multicast_macs.add(mac.ip_to_multicast_mac(multicast_ip))
        if multicast_mac:
            self.multicast_macs.add(multicast_mac)

    def leave_multicast(self, multicast_ip=None, multicast_mac=None):
        if multicast_ip:
            self.multicast_ips.discard(multicast_ip)
            self.multicast_macs.discard(mac.ip_to_multicast_mac(multicast_ip))
        if multicast_mac:
            self.multicast_macs.discard(multicast_mac)

    def accepts_frame(self, frame) -> bool:
        """Arayuzun gelen Layer 2 cercevesini kabul edip etmeyecegini belirler."""
        if mac.is_broadcast_mac(frame.dst_mac):
            return True
        if frame.dst_mac == self.mac_address:
            return True
        if frame.dst_mac in self.multicast_macs:
            return True
        return False

    def send(self, frame) -> bool:
        """Cerceveyi bagli karsi arayuzun inbox kuyruguna iletir."""
        if not self.oper_up or self.peer is None or not self.peer.oper_up:
            return False
        self.peer.inbox.put(frame)
        return True

    def connect_to(self, other_interface, cable_type="CAT6", distance=10):
        cost = cable.calculate_cable_cost(cable_type, distance)
        self.cable_type = cable_type
        self.distance = distance
        self.cost = cost

        other_interface.cable_type = cable_type
        other_interface.distance = distance
        other_interface.cost = cost

        self.peer = other_interface
        other_interface.peer = self

        self.set_link_state(True)
        other_interface.set_link_state(True)

    def disconnect(self):
        if self.peer:
            self.peer.cable_type = None
            self.peer.distance = 0
            self.peer.cost = 1.0
            self.peer.peer = None
            self.peer.set_link_state(False)

        self.cable_type = None
        self.distance = 0
        self.cost = 1.0
        self.peer = None
        self.set_link_state(False)

    def __str__(self):
        title = Fore.CYAN + Style.BRIGHT
        label = Fore.YELLOW
        value = Fore.GREEN

        return (
            f"{title}{self.interface_type} adapter {self.name}:{Style.RESET_ALL}\n"
            f"{label}   Media State. . . . . . . . . : {value}{'Media connected' if self.link_up else 'Media disconnected'}\n"
            f"{label}   Physical Address . . . . . . : {value}{mac.bytes_to_mac(self.mac_address)}\n"
            f"{label}   DHCP Enabled . . . . . . . . : {value}{'Yes' if self.is_dhcp_enabled else 'No'}\n"
            f"{label}   IPv4 Address . . . . . . . . : {value}{self.ip_address}\n"
            f"{label}   Subnet Mask. . . . . . . . . : {value}{self.subnet_mask}\n"
            f"{label}   Default Gateway. . . . . . . : {value}{self.gateway_address}\n"
            f"{label}   DHCP Server. . . . . . . . . : {value}{self.dhcp_server_address}\n"
            f"{label}   DNS Server . . . . . . . . . : {value}{self.dns_server_address}\n"
        )
