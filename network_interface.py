from numpy.distutils.fcompiler import none

import mac
from colorama import Fore, Back, Style, init

init(autoreset=True)

# Veri Gönderme (TX/Transmit)
# Veri Alma (RX/Receive)
# Bağlantı Durumu (LINK_UP/LINK_DOWN)
# Bağlantı Hızı
# Dublex (HALF/FULL)
# Fiziksel bağlantı ve Mantıksal bağlantı

# Hız
# Duplex türü
# MTU(Maximum Transmission Unit) tek ağ paketinin maksimum byte boyutu

class NetworkInterface:
    def __init__(
            self,
            name,
            interface_type,
            mac_address = None,
            ip_address = None,
            subnet_mask = None,
            gateway = None,
    ):
        # Identity
        self.name = name
        self.interface_type = interface_type

        # Hardware / Link
        self.mac_address = mac_address or mac.generate_mac()
        self.is_connected = False

        # Network Configuration
        self.ip_address = ip_address
        self.subnet_mask = subnet_mask
        self.gateway = gateway

        # Statistics
        self.rx_bytes = 0
        self.tx_bytes = 0
        self.rx_packets = 0
        self.tx_packets = 0
        self.rx_errors = 0
        self.tx_errors = 0

        # Interface State
        self.admin_up = False # Administrative State
        self.oper_up = False # Operational State

    def enable(self):
        """Enable interface administratively"""
        self.admin_up = True
        self.update_oper_state()

    def disable(self):
        self.admin_up = False
        self.update_oper_state()

    def update_oper_state(self):
        """Update operational state based on admin and physical link"""
        self.oper_up = self.admin_up and self.is_connected

    def set_link_state(self, connected):
        """Update physical link state"""
        self.is_connected = connected
        self.update_oper_state()

    def set_ip(self, ip_address, subnet_mask=None, gateway=None):
        self.ip_address = ip_address
        self.subnet_mask = subnet_mask
        self.gateway = gateway

    def get_status(self):
        return {
            f"Administrative State: {self.admin_up}"
            f"Operational State   ": "UP" if self.oper_up else "DOWN"
        }

    def __str__(self):
        title = Fore.CYAN + Style.BRIGHT
        label = Fore.YELLOW
        value = Fore.GREEN

        return (
            f"{title}{self.interface_type} adapter {self.name}:{Style.RESET_ALL}\n"
            f"{label}   Media State. . . . . . . . . : {value}{'Media connected' if self.is_connected else 'Media Disconnected'}\n"
            f"{label}   Physical Address . . . . . . : {value}{mac.bytes_to_mac(self.mac_address)}\n"
            f"{label}   IPv4 Address . . . . . . . . : {value}{self.ip_address}\n"
            f"{label}   Subnet Mask. . . . . . . . . : {value}{self.subnet_mask}\n"
            f"{label}   Default Gateway. . . . . . . : {value}{self.gateway}"
        )

    def get_mac_address(self):
        return self.mac_address