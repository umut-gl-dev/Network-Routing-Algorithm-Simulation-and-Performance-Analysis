import network_interface as nif
from ethernet_interface import *
from wlan_interface import *
import os

# Belirtilen byte uzunluğunda rastgele veri üretir
def create_payload(length: int) -> bytes:
    return os.urandom(length)

class NetworkDevice:
    def __init__(
            self,
            name = None,
            device_type = None
    ):
        self.name = name
        self.device_type = device_type
        self.network_interfaces = {
            'ETHERNET': [],
            'WLAN': []
        }
        self.connection = False
        self.linked_devices = dict()
        self.arp_table = {
            'IPv4': [],
            'MAC' : []
        }
        self.on_start()

    def create_network_interface(
            self,
            interface_type
    ):
        if interface_type == 'ETHERNET':
            self.network_interfaces[interface_type].append(EthernetInterface(
                'eth' + str(len(self.network_interfaces[interface_type]))
            ))
        elif interface_type == 'WLAN':
            self.network_interfaces[interface_type].append(WLANInterface(
                'wlan' + str(len(self.network_interfaces[interface_type]))
            ))
        else:
            return None

    def create_frame(self):
        return (
            # kaynak ip
            # hedef ip
            # kaynak mac
            # hedef mac
            # payload
        )

    def send_frame(self):
        pass

    def activate_all(self):
        for type, interfaces in self.network_interfaces.items():
            for interface in interfaces:
                interface.enable()

    def activate_interface(self, name):
        for type, interfaces in self.network_interfaces.items():
            for interface in interfaces:
                if interface.name == name:
                    interface.enable()

    def deactivate_all(self):
        for type, interfaces in self.network_interfaces.items():
            for interface in interfaces:
                interface.disable()

    def deactivate_interface(self, name):
        for type, interfaces in self.network_interfaces.items():
            for interface in interfaces:
                if interface.name == name:
                    interface.disable()

    def ipconfig(self):
        for type, interfaces in self.network_interfaces.items():
            for interface in interfaces:
                print(interface)

    def connect_to(self, other):
        for type, interfaces in self.network_interfaces.items():
            for interface in interfaces:
                for other_interface in other.network_interfaces[type]:
                    if (interface.link_up == False) and (other_interface.link_up == False):
                        interface.connect_to(other_interface)
                        self.linked_devices[interface] = other_interface
                        other.linked_devices[other_interface] = interface
                        self.connection = True
                        other.connection = True
                        return True
        return False

    def check_mac_address(self, address):
        for type, interfaces in self.network_interfaces.items():
            for interface in interfaces:
                if (interface.mac_address == address):
                    return True


    def disconnect_from(self, other):
        temp_interface = NetworkInterface()
        temp_other_interface = NetworkInterface()

        for interface, other_interface in self.linked_devices.items():
            if(other.check_mac_address(other_interface.mac_address)):
                interface.disconnect()
                other_interface.disconnect()
                temp_interface = interface
                temp_other_interface = other_interface

        self.linked_devices.pop(temp_interface)
        other.linked_devices.pop(temp_other_interface)

        self.update_connection_state()
        other.update_connection_state()

    def update_connection_state(self):
        self.connection = (len(self.linked_devices) > 0)

    def on_start(self):
        self.activate_all()

    def on_update(self):
        pass