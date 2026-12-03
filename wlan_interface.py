from network_interface import *


class WLANInterface(NetworkInterface):
    def __init__(self, name, device=None):
        super().__init__(name, interface_type='WLAN', device=device)
