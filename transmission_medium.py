# Hangi iki interface'in birbirine bağlı olduğunu bilmeli
# Bağlantının aktif olup olmadığını kontrol etmeli
# Interface'lerin veri iletip iletemeyeceğini kontrol etmeli
# Veriyi bir interface'den diğerine aktarmalı
# Bant genişliğine göre iletim süresini hesaplamalı
# Propogation delay hesaplamalı
# Paket kaybı ve bit hata oranı gibi özellikleri simüle etmeli

# PC0 --- TransmissionMedium --- PC1

#                     Data_size x 8
# T(transmission) = -----------------
#                       Bandwidth
#
#                        Distance
# T(propagation) = --------------------
#                    PropagationSpeed
#
# T(total) = T(transmission) + T(propagation)

import network_device as nd

class TransmissionMedium:
    def __init__(
            self,
            device0 = None,
            device1 = None,
            transmission_type = None
    ):
        self.end_devices = [device0, device1]
        self.transmission_type = transmission_type