from network_interface import *

class EthernetInterface(NetworkInterface):
    def __init__(
            self,
            name
    ):
        super().__init__(name, interface_type='ETHERNET')