import mac
from colorama import Fore, Back, Style, init
from queue import Queue
init(autoreset=True)

BROADCAST_MAC = bytes.fromhex('FF FF FF FF FF FF')

class NetworkInterface:
    def __init__(
            self,
            name = None,
            interface_type = None
    ):
        self.name = name
        self.interface_type = interface_type
        self.mac_address = mac.generate_mac()
        self.ip_address = None
        self.subnet_mask = None
        self.gateway_address = None
        self.dhcp_server_address = None
        self.is_dhcp_enabled = True

        self.admin_up = False
        self.oper_up = False
        self.link_up = False

        self.peer = None
        self.inbox = Queue() # frame'leri saklayan kuyruk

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

    def get_mac_address(self):
        return self.mac_address

    def configure_network(
            self,
            ip_address,
            subnet_mask,
            gateway_address,
            is_dhcp_enabled,
            dhcp_server_address,
    ):
        self.ip_address = ip_address
        self.subnet_mask = subnet_mask
        self.gateway_address = gateway_address
        self.is_dhcp_enabled = is_dhcp_enabled
        self.dhcp_server_address = dhcp_server_address

    def connect_to(self, other_interface):
        self.peer = other_interface
        other_interface.peer = self.peer
        self.set_link_state(True)
        other_interface.set_link_state(True)

    def disconnect(self):
        if self.peer:
            self.peer.set_link_state(False)
            self.peer.peer = None
        self.set_link_state(False)
        self.peer = None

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
        )