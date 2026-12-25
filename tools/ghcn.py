"""Shared constants and code lists for the GHCN-Daily mirror.

Every code meaning here is quoted or condensed from NOAA's GHCN-Daily
readme.txt (version 3.35), section III (elements and flags) and section IV
(network codes):
https://noaa-ghcn-pds.s3.amazonaws.com/readme.txt
"""
from __future__ import annotations

import re

BUCKET = "noaa-ghcn-pds"
UPSTREAM_HTTPS = f"https://{BUCKET}.s3.amazonaws.com"
PUBLIC_BASE = "https://data.source.coop/portolan-mirrors/noaa-ghcn-daily"
HOSTING_PAGE = "https://source.coop/portolan-mirrors/noaa-ghcn-daily"
REPO = "https://github.com/portolan-mirrors/noaa-ghcn-daily"
BROWSER = "https://browser.portolan-sdi.org/#/external/"

BY_YEAR = "parquet/by_year/"
BY_STATION = "parquet/by_station/"

# The station metadata files a build reads. ETags of these go in the state.
STATION_FILES = ("ghcnd-stations.txt", "ghcnd-inventory.txt",
                 "ghcnd-countries.txt", "ghcnd-states.txt")

# YEAR=1750 holds rows dated 1750 for Australian stations whose inventory
# starts far later, was last written in January 2025 while every other year
# is rewritten with each update, and precedes the archive's first year (1763,
# readme.txt and ghcnd-inventory.txt). It is left out; see known issues.
EXCLUDED_YEARS = {1750}

# readme.txt section IV: "The network code has the following five values"
# (the list that follows has ten).
NETWORKS = {
    "0": "Unspecified (station identified by up to eight alphanumeric characters)",
    "1": "Community Collaborative Rain, Hail and Snow (CoCoRaHS)",
    "C": "U.S. Cooperative Network",
    "E": "ECA&D non-blended dataset identifier",
    "M": "World Meteorological Organization ID",
    "N": "National Meteorological or Hydrological Center identifier",
    "P": "Pre-Coop (NCEI identifier for records before the U.S. Weather Bureau Coop program)",
    "R": "U.S. Interagency Remote Automatic Weather Station (RAWS)",
    "S": "U.S. NRCS Snowpack Telemetry (SNOTEL)",
    "W": "WBAN identification number",
}

# readme.txt section III. Units as NOAA states them.
ELEMENTS = {
    "PRCP": "Precipitation (tenths of mm)",
    "SNOW": "Snowfall (mm)",
    "SNWD": "Snow depth (mm)",
    "TMAX": "Maximum temperature (tenths of degrees C)",
    "TMIN": "Minimum temperature (tenths of degrees C)",
    "ACMC": "Average cloudiness midnight to midnight from 30-second ceilometer data (percent)",
    "ACMH": "Average cloudiness midnight to midnight from manual observations (percent)",
    "ACSC": "Average cloudiness sunrise to sunset from 30-second ceilometer data (percent)",
    "ACSH": "Average cloudiness sunrise to sunset from manual observations (percent)",
    "ADPT": "Average dew point temperature for the day (tenths of degrees C)",
    "ASLP": "Average sea level pressure for the day (hPa * 10)",
    "ASTP": "Average station level pressure for the day (hPa * 10)",
    "AWBT": "Average wet bulb temperature for the day (tenths of degrees C)",
    "AWDR": "Average daily wind direction (degrees)",
    "AWND": "Average daily wind speed (tenths of meters per second)",
    "DAEV": "Number of days included in the multiday evaporation total (MDEV)",
    "DAPR": "Number of days included in the multiday precipitation total (MDPR)",
    "DASF": "Number of days included in the multiday snowfall total (MDSF)",
    "DATN": "Number of days included in the multiday minimum temperature (MDTN)",
    "DATX": "Number of days included in the multiday maximum temperature (MDTX)",
    "DAWM": "Number of days included in the multiday wind movement (MDWM)",
    "DWPR": "Number of days with non-zero precipitation included in the multiday precipitation total (MDPR)",
    "EVAP": "Evaporation of water from evaporation pan (tenths of mm)",
    "FMTM": "Time of fastest mile or fastest 1-minute wind (hours and minutes, HHMM)",
    "FRGB": "Base of frozen ground layer (cm)",
    "FRGT": "Top of frozen ground layer (cm)",
    "FRTH": "Thickness of frozen ground layer (cm)",
    "GAHT": "Difference between river and gauge height (cm)",
    "MDEV": "Multiday evaporation total (tenths of mm; use with DAEV)",
    "MDPR": "Multiday precipitation total (tenths of mm; use with DAPR and DWPR)",
    "MDSF": "Multiday snowfall total",
    "MDTN": "Multiday minimum temperature (tenths of degrees C; use with DATN)",
    "MDTX": "Multiday maximum temperature (tenths of degrees C; use with DATX)",
    "MDWM": "Multiday wind movement (km)",
    "MNPN": "Daily minimum temperature of water in an evaporation pan (tenths of degrees C)",
    "MXPN": "Daily maximum temperature of water in an evaporation pan (tenths of degrees C)",
    "PGTM": "Peak gust time (hours and minutes, HHMM)",
    "PSUN": "Daily percent of possible sunshine (percent)",
    "RHAV": "Average relative humidity for the day (percent)",
    "RHMN": "Minimum relative humidity for the day (percent)",
    "RHMX": "Maximum relative humidity for the day (percent)",
    "TAXN": "Average daily temperature computed as (TMAX+TMIN)/2.0 (tenths of degrees C)",
    "TAVG": "Average daily temperature (tenths of degrees C)",
    "THIC": "Thickness of ice on water (tenths of mm)",
    "TOBS": "Temperature at the time of observation (tenths of degrees C)",
    "TSUN": "Daily total sunshine (minutes)",
    "WDF1": "Direction of fastest 1-minute wind (degrees)",
    "WDF2": "Direction of fastest 2-minute wind (degrees)",
    "WDF5": "Direction of fastest 5-second wind (degrees)",
    "WDFG": "Direction of peak wind gust (degrees)",
    "WDFI": "Direction of highest instantaneous wind (degrees)",
    "WDFM": "Fastest mile wind direction (degrees)",
    "WDMV": "24-hour wind movement (km)",
    "WESD": "Water equivalent of snow on the ground (tenths of mm)",
    "WESF": "Water equivalent of snowfall (tenths of mm)",
    "WSF1": "Fastest 1-minute wind speed (tenths of meters per second)",
    "WSF2": "Fastest 2-minute wind speed (tenths of meters per second)",
    "WSF5": "Fastest 5-second wind speed (tenths of meters per second)",
    "WSFG": "Peak gust wind speed (tenths of meters per second)",
    "WSFI": "Highest instantaneous wind speed (tenths of meters per second)",
    "WSFM": "Fastest mile wind speed (tenths of meters per second)",
}

WEATHER_TYPES = {
    "01": "Fog, ice fog, or freezing fog (may include heavy fog)",
    "02": "Heavy fog or heavy freezing fog (not always distinguished from fog)",
    "03": "Thunder",
    "04": "Ice pellets, sleet, snow pellets, or small hail",
    "05": "Hail (may include small hail)",
    "06": "Glaze or rime",
    "07": "Dust, volcanic ash, blowing dust, blowing sand, or blowing obstruction",
    "08": "Smoke or haze",
    "09": "Blowing or drifting snow",
    "10": "Tornado, waterspout, or funnel cloud",
    "11": "High or damaging winds",
    "12": "Blowing spray",
    "13": "Mist",
    "14": "Drizzle",
    "15": "Freezing drizzle",
    "16": "Rain (may include freezing rain, drizzle, and freezing drizzle)",
    "17": "Freezing rain",
    "18": "Snow, snow pellets, snow grains, or ice crystals",
    "19": "Unknown source of precipitation",
    "21": "Ground fog",
    "22": "Ice fog or freezing fog",
}

WEATHER_VICINITY = {
    "01": "Fog, ice fog, or freezing fog (may include heavy fog)",
    "03": "Thunder",
    "07": "Ash, dust, sand, or other blowing obstruction",
    "18": "Snow or ice crystals",
    "20": "Rain or snow shower",
}

GROUND_COVER = {
    "0": "unknown", "1": "grass", "2": "fallow", "3": "bare ground",
    "4": "brome grass", "5": "sod", "6": "straw mulch", "7": "grass muck",
    "8": "bare muck",
}
SOIL_DEPTH = {"1": "5 cm", "2": "10 cm", "3": "20 cm", "4": "50 cm",
              "5": "100 cm", "6": "150 cm", "7": "180 cm"}

CORE_ELEMENTS = ("PRCP", "SNOW", "SNWD", "TMAX", "TMIN")


def element_description(code: str) -> str:
    """What an element code measures, in NOAA's words, with its unit.

    Codes the readme does not define come back as such rather than guessed.
    """
    if code in ELEMENTS:
        return ELEMENTS[code]
    m = re.fullmatch(r"S([NX])(\d)(\d)", code)
    if m:
        kind = "Minimum" if m.group(1) == "N" else "Maximum"
        cover = GROUND_COVER.get(m.group(2), f"ground cover code {m.group(2)}")
        depth = SOIL_DEPTH.get(m.group(3), f"depth code {m.group(3)} (not in readme.txt)")
        return f"{kind} soil temperature under {cover} at {depth} (tenths of degrees C)"
    m = re.fullmatch(r"W([TV])(\d\d)", code)
    if m:
        table = WEATHER_TYPES if m.group(1) == "T" else WEATHER_VICINITY
        label = "Weather type" if m.group(1) == "T" else "Weather in the vicinity"
        meaning = table.get(m.group(2))
        if meaning:
            return f"{label}: {meaning} (a row means it was observed)"
    return "Element code not defined in readme.txt"


def by_year_href(key: str) -> str:
    return f"{UPSTREAM_HTTPS}/{key}"


def md5_multihash(etag: str) -> str | None:
    """file:checksum for a single-part object: the ETag is the MD5.

    A multipart ETag (it carries a "-<parts>" suffix) is not an MD5 of the
    bytes, so it yields no checksum.
    """
    etag = etag.strip('"')
    if "-" in etag or not re.fullmatch(r"[0-9a-f]{32}", etag):
        return None
    return "d50110" + etag


def browser_url(public_url: str) -> str:
    return BROWSER + public_url.split("://", 1)[1]
