from network_device import *

class Switch(NetworkDevice):
    def __init__(
            self,
            name,
    ):
        super().__init__(name, 'SWITCH')
        # 8 ethernet portu var
        for i in range(8):
            self.create_network_interface('ETHERNET')
