"""
Offline prayer time calculation for Steady Pomodoro.

The astronomy follows Jean Meeus, "Astronomical Algorithms", and the method
rules (angles, built-in minute offsets, Moonsighting Committee seasonal
twilight, high-latitude safety limits, rounding) follow the open-source Adhan
library (github.com/batoulapps/adhan, MIT licence), which many prayer apps
are built on. Times are worked out in UTC and shown in the computer's own
time zone, so daylight saving is handled by the OS.
"""

from __future__ import annotations

import calendar
import math
from datetime import date, datetime, timedelta, timezone

PRAYERS = ["fajr", "dhuhr", "asr", "maghrib", "isha"]

NAMES = {
    "fajr": ("Fajr", "الفجر"),
    "dhuhr": ("Dhuhr", "الظهر"),
    "asr": ("Asr", "العصر"),
    "maghrib": ("Maghrib", "المغرب"),
    "isha": ("Isha", "العشاء"),
}

# fajr / isha / maghrib: sun angles below the horizon.
# isha_minutes: Isha is a fixed time after sunset instead of an angle.
# offsets: minute tweaks each authority builds into its published times.
METHODS = {
    "mwl": {"name": "Muslim World League", "fajr": 18, "isha": 17, "offsets": {"dhuhr": 1}},
    "moonsighting": {
        "name": "Moonsighting Committee", "fajr": 18, "isha": 18,
        "offsets": {"dhuhr": 5, "maghrib": 3}, "seasonal": True,
    },
    "isna": {"name": "North America (ISNA)", "fajr": 15, "isha": 15, "offsets": {"dhuhr": 1}},
    "egypt": {"name": "Egyptian General Authority", "fajr": 19.5, "isha": 17.5, "offsets": {"dhuhr": 1}},
    "karachi": {"name": "Karachi (Univ. of Islamic Sciences)", "fajr": 18, "isha": 18, "offsets": {"dhuhr": 1}},
    "makkah": {"name": "Umm al-Qura (Makkah)", "fajr": 18.5, "isha_minutes": 90},
    "dubai": {
        "name": "Dubai", "fajr": 18.2, "isha": 18.2,
        "offsets": {"sunrise": -3, "dhuhr": 3, "asr": 3, "maghrib": 3},
    },
    "qatar": {"name": "Qatar", "fajr": 18, "isha_minutes": 90},
    "kuwait": {"name": "Kuwait", "fajr": 18, "isha": 17.5},
    "singapore": {
        "name": "Singapore", "fajr": 20, "isha": 18,
        "offsets": {"dhuhr": 1}, "round_up": True,
    },
    "turkey": {
        "name": "Türkiye (Diyanet)", "fajr": 18, "isha": 17,
        "offsets": {"sunrise": -7, "dhuhr": 5, "asr": 4, "maghrib": 7},
    },
    "tehran": {"name": "Tehran (Institute of Geophysics)", "fajr": 17.7, "isha": 14, "maghrib": 4.5},
}

ASR_METHODS = {
    "standard": ("Standard (Shafi'i, Maliki, Hanbali)", 1),
    "hanafi": ("Hanafi", 2),
}

# Used where Fajr or Isha fall very late or never arrive (far from the equator in summer).
HIGH_LAT_RULES = {
    "middle": "Middle of the night",
    "seventh": "One-seventh of the night",
    "angle": "Twilight angle",
}

# A starting list; anything else can be entered as a custom location.
CITIES = [
    ("Adelaide", -34.9285, 138.6007),
    ("Amman", 31.9539, 35.9106),
    ("Auckland", -36.8485, 174.7633),
    ("Birmingham", 52.4862, -1.8904),
    ("Brisbane", -27.4698, 153.0251),
    ("Cairo", 30.0444, 31.2357),
    ("Canberra", -35.2809, 149.1300),
    ("Cape Town", -33.9249, 18.4241),
    ("Chicago", 41.8781, -87.6298),
    ("Darwin", -12.4634, 130.8456),
    ("Dhaka", 23.8103, 90.4125),
    ("Doha", 25.2854, 51.5310),
    ("Dubai", 25.2048, 55.2708),
    ("Hobart", -42.8821, 147.3272),
    ("Istanbul", 41.0082, 28.9784),
    ("Jakarta", -6.2088, 106.8456),
    ("Johannesburg", -26.2041, 28.0473),
    ("Karachi", 24.8607, 67.0011),
    ("Kuala Lumpur", 3.1390, 101.6869),
    ("Lahore", 31.5204, 74.3587),
    ("London", 51.5074, -0.1278),
    ("Los Angeles", 34.0522, -118.2437),
    ("Madinah", 24.5247, 39.5692),
    ("Makkah", 21.3891, 39.8579),
    ("Manchester", 53.4808, -2.2426),
    ("Melbourne", -37.8136, 144.9631),
    ("New York", 40.7128, -74.0060),
    ("Perth", -31.9505, 115.8605),
    ("Riyadh", 24.7136, 46.6753),
    ("Singapore", 1.3521, 103.8198),
    ("Sydney", -33.8688, 151.2093),
    ("Toronto", 43.6532, -79.3832),
]

# ---------------------------------------------------------------- astronomy


def _unwind(a: float) -> float:
    return a - 360.0 * math.floor(a / 360.0)


def _closest(a: float) -> float:
    if -180.0 <= a <= 180.0:
        return a
    return a - 360.0 * round(a / 360.0)


def _sin(d): return math.sin(math.radians(d))
def _cos(d): return math.cos(math.radians(d))


def _julian(y: int, m: int, d: int) -> float:
    """Julian day at 0h UT."""
    if m <= 2:
        y -= 1
        m += 12
    a = math.floor(y / 100)
    b = math.floor(2 - a + a / 4)
    return int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + d + b - 1524.5


class _Sun:
    """Apparent solar coordinates for a Julian day (Meeus ch. 22 and 25)."""

    def __init__(self, jd: float) -> None:
        t = (jd - 2451545.0) / 36525
        l0 = _unwind(280.4664567 + 36000.76983 * t + 0.0003032 * t * t)
        lp = _unwind(218.3165 + 481267.8813 * t)
        node = _unwind(125.04452 - 1934.136261 * t + 0.0020708 * t * t + t ** 3 / 450000)
        anomaly = _unwind(357.52911 + 35999.05029 * t - 0.0001537 * t * t)
        mr = math.radians(anomaly)
        centre = (
            (1.914602 - 0.004817 * t - 0.000014 * t * t) * math.sin(mr)
            + (0.019993 - 0.000101 * t) * math.sin(2 * mr)
            + 0.000289 * math.sin(3 * mr)
        )
        omega = 125.04 - 1934.136 * t
        lam = math.radians(_unwind(l0 + centre - 0.00569 - 0.00478 * _sin(omega)))
        jd_t = t * 36525 + 2451545.0
        theta0 = _unwind(
            280.46061837 + 360.98564736629 * (jd_t - 2451545) + 0.000387933 * t * t - t ** 3 / 38710000
        )
        d_psi = (
            (-17.2 / 3600) * _sin(node) - (1.32 / 3600) * _sin(2 * l0)
            - (0.23 / 3600) * _sin(2 * lp) + (0.21 / 3600) * _sin(2 * node)
        )
        d_eps = (
            (9.2 / 3600) * _cos(node) + (0.57 / 3600) * _cos(2 * l0)
            + (0.10 / 3600) * _cos(2 * lp) - (0.09 / 3600) * _cos(2 * node)
        )
        eps0 = 23.439291 - 0.013004167 * t - 0.0000001639 * t * t + 0.0000005036 * t ** 3
        eps = math.radians(eps0 + 0.00256 * _cos(omega))
        self.declination = math.degrees(math.asin(math.sin(eps) * math.sin(lam)))
        self.right_ascension = _unwind(
            math.degrees(math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam)))
        )
        self.sidereal = theta0 + (d_psi * 3600 * _cos(eps0 + d_eps)) / 3600


def _interp(y2, y1, y3, n):
    a, b = y2 - y1, y3 - y2
    return y2 + n / 2 * (a + b + n * (b - a))


def _interp_angles(y2, y1, y3, n):
    a, b = _unwind(y2 - y1), _unwind(y3 - y2)
    return y2 + n / 2 * (a + b + n * (b - a))


class _SolarDay:
    """Transit and hour-angle times (hours from 0h UT) for one date (Meeus ch. 15)."""

    def __init__(self, day: date, lat: float, lng: float) -> None:
        jd = _julian(day.year, day.month, day.day)
        self.lat, self.lng = lat, lng
        self.prev, self.sun, self.next = _Sun(jd - 1), _Sun(jd), _Sun(jd + 1)
        m0 = (self.sun.right_ascension - lng - self.sun.sidereal) / 360
        self.m0 = m0 - math.floor(m0)
        theta = _unwind(self.sun.sidereal + 360.985647 * self.m0)
        alpha = _unwind(_interp_angles(
            self.sun.right_ascension, self.prev.right_ascension, self.next.right_ascension, self.m0
        ))
        h = _closest(theta + lng - alpha)
        self.transit = (self.m0 - h / 360) * 24
        self.sunrise = self.hour_angle(-50.0 / 60.0, False)
        self.sunset = self.hour_angle(-50.0 / 60.0, True)

    def hour_angle(self, altitude: float, after_transit: bool):
        s, p, n, lat = self.sun, self.prev, self.next, self.lat
        cos_h0 = (_sin(altitude) - _sin(lat) * _sin(s.declination)) / (_cos(lat) * _cos(s.declination))
        if not -1.0 <= cos_h0 <= 1.0:
            return None
        h0 = math.degrees(math.acos(cos_h0))
        m = self.m0 + h0 / 360 if after_transit else self.m0 - h0 / 360
        theta = _unwind(s.sidereal + 360.985647 * m)
        alpha = _unwind(_interp_angles(s.right_ascension, p.right_ascension, n.right_ascension, m))
        delta = _interp(s.declination, p.declination, n.declination, m)
        big_h = theta + self.lng - alpha
        alt = math.degrees(math.asin(
            _sin(lat) * _sin(delta) + _cos(lat) * _cos(delta) * _cos(big_h)
        ))
        denom = 360 * _cos(delta) * _cos(lat) * _sin(big_h)
        if denom == 0:
            return None
        return (m + (alt - altitude) / denom) * 24

    def asr(self, shadow: int):
        tangent = abs(self.lat - self.sun.declination)
        angle = math.degrees(math.atan(1.0 / (shadow + math.tan(math.radians(tangent)))))
        return self.hour_angle(angle, True)


# ---------------------------------------------------------------- seasonal twilight


def _days_since_solstice(day_of_year: int, year: int, lat: float) -> int:
    leap = calendar.isleap(year)
    days_in_year = 366 if leap else 365
    if lat >= 0:
        d = day_of_year + 10
        return d - days_in_year if d >= days_in_year else d
    d = day_of_year - (173 if leap else 172)
    return d + days_in_year if d < 0 else d


def _seasonal(lat: float, day: date, coeffs) -> float:
    """Minutes between sunrise and Fajr (or sunset and Isha), Moonsighting Committee."""
    x = abs(lat)
    a, b, c, d = (75 + k / 55.0 * x for k in coeffs)
    dyy = _days_since_solstice(day.timetuple().tm_yday, day.year, lat)
    if dyy < 91:
        return a + (b - a) / 91.0 * dyy
    if dyy < 137:
        return b + (c - b) / 46.0 * (dyy - 91)
    if dyy < 183:
        return c + (d - c) / 46.0 * (dyy - 137)
    if dyy < 229:
        return d + (c - d) / 46.0 * (dyy - 183)
    if dyy < 275:
        return c + (b - c) / 46.0 * (dyy - 229)
    return b + (a - b) / 91.0 * (dyy - 275)


MORNING = (28.65, 19.44, 32.74, 48.10)
EVENING = (25.60, 2.050, -9.210, 6.140)  # "general" shafaq


# ---------------------------------------------------------------- main entry


def calculate(
    day: date,
    lat: float,
    lng: float,
    method: str = "mwl",
    asr: str = "standard",
    tz=None,
    high_lat: str = "middle",
) -> dict:
    """
    Prayer times for `day` as timezone-aware datetimes (in `tz`, or the
    computer's zone when tz is None). Anything that can't be worked out
    (e.g. no sunrise near the poles) maps to None.
    """
    m = METHODS.get(method, METHODS["mwl"])
    shadow = ASR_METHODS.get(asr, ASR_METHODS["standard"])[1]
    solar = _SolarDay(day, lat, lng)
    tomorrow = _SolarDay(day + timedelta(days=1), lat, lng)

    def secs(hours, offset_days=0):
        """Whole seconds from 0h UT on `day` (fractions dropped, as Adhan does)."""
        if hours is None or math.isnan(hours):
            return None
        return math.floor(hours * 3600) + offset_days * 86400

    transit = secs(solar.transit)
    sunrise = secs(solar.sunrise)
    sunset = secs(solar.sunset)
    next_sunrise = secs(tomorrow.sunrise, 1)
    if None in (transit, sunrise, sunset, next_sunrise):
        return {k: None for k in ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")}
    night = next_sunrise - sunset

    rule = high_lat if high_lat in HIGH_LAT_RULES else "middle"

    def portion(angle):
        if rule == "seventh":
            return 1 / 7
        if rule == "angle":
            return angle / 60
        return 1 / 2

    # Fajr
    fajr = secs(solar.hour_angle(-m["fajr"], False))
    if m.get("seasonal"):
        if lat >= 55:
            fajr = sunrise - int(night / 7)
        safe = sunrise - int(round(_seasonal(lat, day, MORNING) * 60))
    else:
        safe = sunrise - int(portion(m["fajr"]) * night)
    if fajr is None or fajr < safe:
        fajr = safe

    # Isha
    if "isha_minutes" in m:
        isha = sunset + m["isha_minutes"] * 60
    else:
        isha = secs(solar.hour_angle(-m["isha"], True))
        if m.get("seasonal"):
            if lat >= 55:
                isha = sunset + int(night / 7)
            safe = sunset + int(round(_seasonal(lat, day, EVENING) * 60))
        else:
            safe = sunset + int(portion(m["isha"]) * night)
        if isha is None or isha > safe:
            isha = safe

    # Maghrib (angle-based only for methods that define one)
    maghrib = sunset
    if "maghrib" in m:
        by_angle = secs(solar.hour_angle(-m["maghrib"], True))
        if by_angle is not None and sunset < by_angle < isha:
            maghrib = by_angle

    asr_t = secs(solar.asr(shadow))

    raw = {
        "fajr": fajr,
        "sunrise": sunrise,
        "dhuhr": transit,
        "asr": asr_t,
        "maghrib": maghrib,
        "isha": isha,
    }

    midnight_utc = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    offsets = m.get("offsets", {})
    out = {}
    for name, value in raw.items():
        if value is None:
            out[name] = None
            continue
        value += offsets.get(name, 0) * 60
        whole, rest = divmod(value, 60)
        if m.get("round_up"):
            whole += 1 if rest > 0 else 0
        else:
            whole += 1 if rest >= 30 else 0
        out[name] = (midnight_utc + timedelta(minutes=whole)).astimezone(tz)
    return out
