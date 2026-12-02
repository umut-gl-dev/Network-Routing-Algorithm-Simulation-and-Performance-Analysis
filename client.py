from network_device import *

class Client(NetworkDevice):
    def __init__(
            self,
            name
    ):
        super().__init__(name, 'CLIENT')
        # 1 ethernet portu var
        self.create_network_interface('ETHERNET')
        # 1 kablosuz bağlantı yapabiliyor
        self.create_network_interface('WLAN')