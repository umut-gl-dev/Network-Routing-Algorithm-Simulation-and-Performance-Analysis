CABLE_TYPES = {
    "WAN_SERIAL": {
        "SERIAL_RS232": {"speed": 2, "max_distance": 15}, #Speed Mbps  Max distane metres
        "SERIAL_V35": {"speed": 45, "max_distance": 1500},
        "COAX_RG6": {"speed": 500, "max_distance": 500},
    },
    "COPPER": {
        "CAT5": {"speed": 100, "max_distance": 100},
        "CAT5E": {"speed": 1000, "max_distance": 100},
        "CAT6": {"speed": 2500, "max_distance": 100},
        "CAT6A": {"speed": 10000, "max_distance": 100},
        "CAT8": {"speed": 40000, "max_distance": 30},
    },
    "DATACENTER": {
        "DAC_TWINAX": {"speed": 25000, "max_distance": 7},
        "AOC_OPTIC": {"speed": 40000, "max_distance": 100},
    },
    "FIBER_MULTIMODE": {
        "FIBER_OM2": {"speed": 1000, "max_distance": 550},
        "FIBER_OM3": {"speed": 10000, "max_distance": 300},
        "FIBER_OM4": {"speed": 25000, "max_distance": 400},
    },
    "FIBER_SINGLEMODE": {
        "FIBER_OS1": {"speed": 10000, "max_distance": 10000},
        "FIBER_OS2_ER": {"speed": 100000, "max_distance": 40000},
        "FIBER_OS2_ZR": {"speed": 400000, "max_distance": 80000},
    },
}
def get_cable_speed(cable_type):
    for category in CABLE_TYPES:
        if cable_type in CABLE_TYPES[category]:
            return CABLE_TYPES[category][cable_type]["speed"]
    return None

def get_cable_max_distance(cable_type):
    for category in CABLE_TYPES:
        if cable_type in CABLE_TYPES[category]:
            return CABLE_TYPES[category][cable_type]["max_distance"]
    return None
def calculate_cable_cost(cable_type, distance):
    if get_cable_speed(cable_type) is None or distance <= 0 or distance > get_cable_max_distance(cable_type):
        raise ValueError("Geçersiz kablo tipi veya mesafe")
    return round(10000 / get_cable_speed(cable_type) + distance / 100, 2)



    
    