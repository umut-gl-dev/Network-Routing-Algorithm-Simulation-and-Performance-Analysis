import network_interface as nif
from ethernet_interface import *
from wlan_interface import *
from network_device import *
from mac import *
from client import *

def main():
    pc0 = Client('PC0')
    pc1 = Client('PC1')

    pc0.connect_to(pc1)
    pc0.disconnect_from(pc1)

    pc0.ipconfig()
    pc1.ipconfig()

if __name__ == "__main__":
    main()




















# unicast
# multicast
# broadcast
# universally
# unique
# IGMP