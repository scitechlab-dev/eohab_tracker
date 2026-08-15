import math

EARTH_RADIUS_KM = 6371.0
KM_PER_NM = 1.852


def haversine_km(lat1, lon1, lat2, lon2):
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def operation_diameter_nm(launch_lat, launch_lon, landing_lat, landing_lon):
    return haversine_km(launch_lat, launch_lon, landing_lat, landing_lon) / KM_PER_NM
