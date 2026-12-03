import os

from numpy.random._common import interface

from ethernet_interface import *
from wlan_interface import *

def create_payload(length: int) -> bytes:
    """Belirtilen uzunlukta rastgele veri üretir."""
    return os.urandom(length)

class NetworkDevice:
    def __init__(self, name = None, device_type = None):
        self.name = name
        self.device_type = device_type

        self.network_interfaces = {
            'ETHERNET': [],
            'WLAN': []
        }

        self.connection = False
        self.linked_devices = {}

        self.arp_table = {
            'IPv4': [],
            'MAC' : []
        }

        self.on_start()

    def create_network_interface(self, interface_type):
        interfaces = self.network_interfaces.get(interface_type)

        if interfaces is None:
            return None

        prefix = 'eth' if interface_type == 'ETHERNET' else 'wlan'
        interface = (
            EthernetInterface if interface_type == 'ETHERNET'
            else WLANInterface
        )

        interfaces.append(interface(f'{prefix}{len(interfaces)}'))

    def create_frame(self):
        # kaynak ip
        # hedef ip
        # kaynak mac
        # hedef mac
        # payload
        pass

    def send_frame(self):
        pass

    def get_interface(self, name):
        for interfaces in self.network_interfaces.values():
            for interface in interfaces:
                if interface.name == name:
                    return interface

        return None

    def activate_all(self):
        for interfaces in self.network_interfaces.values():
            for interface in interfaces:
                interface.enable()

    def activate_interface(self, name):
        interface = self.get_interface(name)

        if interface:
            interface.enable()

    def deactivate_all(self):
        for interfaces in self.network_interfaces.values():
            for interface in interfaces:
                interface.disable()

    def deactivate_interface(self, name):
        interface = self.get_interface(name)

        if interface:
            interface.disable()

    def ipconfig(self):
        for interfaces in self.network_interfaces.values():
            for interface in interfaces:
                print(interface)

    def connect_to(self, other):
        for interface_type, interfaces in self.network_interfaces.items():
            for interface in interfaces:
                if interface.link_up:
                    continue

                for other_interface in other.network_interfaces[interface_type]:
                    if other_interface.link_up:
                        continue

                    interface.connect_to(other_interface)

                    self.linked_devices[interface] = other_interface
                    other.linked_devices[other_interface] = interface

                    self.update_connection_state()
                    other.update_connection_state()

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

    def update_connection_state(self):
        self.connection = bool(self.linked_devices)

    def on_start(self):
        self.activate_all()

    def on_update(self):
        pass