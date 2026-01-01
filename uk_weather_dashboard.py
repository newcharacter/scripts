#!/usr/bin/env python3
"""
UK Weather Dashboard for Travel Disruption Planning
====================================================
Fetches NWP model data for snow/ice risk assessment in Kent.

Models:
- UKV (Met Office UK Variable, 2km) via Open-Meteo - best local detail, 48hr range
- ECMWF (European Centre) via Open-Meteo - gold standard synoptic
- GFS (American) via Open-Meteo - useful for comparison

Location: Gillingham, Kent (51.38°N, 0.55°E)
"""

import json
import os
import sys
import urllib.request
import urllib.error
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field

# Default Configuration - Gillingham, Kent
DEFAULT_LATITUDE = 51.38
DEFAULT_LONGITUDE = 0.55
DEFAULT_LOCATION_NAME = "Gillingham, Kent"

# Configuration (can be overridden via args or env vars)
LATITUDE = float(os.environ.get("WEATHER_LAT", DEFAULT_LATITUDE))
LONGITUDE = float(os.environ.get("WEATHER_LON", DEFAULT_LONGITUDE))
LOCATION_NAME = os.environ.get("WEATHER_LOCATION", DEFAULT_LOCATION_NAME)

# Open-Meteo API endpoints
OPENMETEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
OPENMETEO_UKMO = "https://api.open-meteo.com/v1/ukmo"
OPENMETEO_ECMWF = "https://api.open-meteo.com/v1/ecmwf"
OPENMETEO_GFS = "https://api.open-meteo.com/v1/gfs"

# Tropical Tidbits for visual charts
TROPICAL_TIDBITS_BASE = "https://www.tropicaltidbits.com/analysis/models"

# Hourly parameters to fetch
HOURLY_PARAMS = [
    "temperature_2m",
    "apparent_temperature",
    "precipitation",
    "rain",
    "snowfall",
    "snow_depth",
    "weather_code",
    "cloud_cover",
    "wind_speed_10m",
    "wind_gusts_10m",
    "relative_humidity_2m",
    "dew_point_2m",
    "freezing_level_height",
]

# WMO Weather Codes relevant to winter weather
WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

# Snow-related weather codes
SNOW_CODES = {71, 73, 75, 77, 85, 86}
FREEZING_CODES = {56, 57, 66, 67}
ICE_RISK_CODES = {45, 48, 56, 57, 66, 67}


@dataclass
class HourlyForecast:
    """Single hour forecast data."""
    time: datetime
    temp_2m: Optional[float] = None
    apparent_temp: Optional[float] = None
    precipitation: Optional[float] = None
    rain: Optional[float] = None
    snowfall: Optional[float] = None
    snow_depth: Optional[float] = None
    weather_code: Optional[int] = None
    cloud_cover: Optional[float] = None
    wind_speed: Optional[float] = None
    wind_gusts: Optional[float] = None
    humidity: Optional[float] = None
    dew_point: Optional[float] = None
    freezing_level: Optional[float] = None

    @property
    def is_snow_likely(self) -> bool:
        """Check if snow is likely this hour."""
        if self.weather_code in SNOW_CODES:
            return True
        if self.snowfall and self.snowfall > 0:
            return True
        return False

    @property
    def is_ice_risk(self) -> bool:
        """Check for ice/frost risk."""
        if self.weather_code in ICE_RISK_CODES:
            return True
        if self.temp_2m is not None and self.temp_2m <= 0:
            return True
        if self.weather_code in FREEZING_CODES:
            return True
        return False

    @property
    def weather_description(self) -> str:
        """Get weather description from code."""
        if self.weather_code is None:
            return "Unknown"
        return WMO_CODES.get(self.weather_code, f"Code {self.weather_code}")


@dataclass
class ModelForecast:
    """Forecast from a single model."""
    model_name: str
    model_id: str
    run_time: Optional[datetime] = None
    hours: list = field(default_factory=list)
    error: Optional[str] = None

    def get_hours_ahead(self, start: int, end: int) -> list:
        """Get forecasts for hours ahead from now."""
        now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
        result = []
        for h in self.hours:
            hours_diff = (h.time - now).total_seconds() / 3600
            if start <= hours_diff <= end:
                result.append(h)
        return result

    def total_snowfall(self, hours_ahead: int = 48) -> float:
        """Calculate total snowfall in next N hours."""
        hours = self.get_hours_ahead(0, hours_ahead)
        return sum(h.snowfall or 0 for h in hours)

    def min_temp(self, hours_ahead: int = 48) -> Optional[float]:
        """Get minimum temperature in next N hours."""
        hours = self.get_hours_ahead(0, hours_ahead)
        temps = [h.temp_2m for h in hours if h.temp_2m is not None]
        return min(temps) if temps else None

    def snow_hours(self, hours_ahead: int = 48) -> list:
        """Get hours with snow."""
        hours = self.get_hours_ahead(0, hours_ahead)
        return [h for h in hours if h.is_snow_likely]

    def ice_hours(self, hours_ahead: int = 48) -> list:
        """Get hours with ice/frost risk."""
        hours = self.get_hours_ahead(0, hours_ahead)
        return [h for h in hours if h.is_ice_risk]


def fetch_json(url: str, timeout: int = 30) -> dict:
    """Fetch JSON from URL with error handling."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json",
    }
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as e:
        raise Exception(f"HTTP {e.code}: {e.reason}")
    except urllib.error.URLError as e:
        raise Exception(f"URL Error: {e.reason}")
    except json.JSONDecodeError as e:
        raise Exception(f"JSON decode error: {e}")


def build_openmeteo_url(base_url: str, extra_params: dict = None) -> str:
    """Build Open-Meteo API URL."""
    params = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "hourly": ",".join(HOURLY_PARAMS),
        "timezone": "UTC",
        "forecast_days": 3,
    }
    if extra_params:
        params.update(extra_params)

    param_str = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{base_url}?{param_str}"


def parse_openmeteo_response(data: dict, model_name: str, model_id: str) -> ModelForecast:
    """Parse Open-Meteo JSON response into ModelForecast."""
    forecast = ModelForecast(model_name=model_name, model_id=model_id)

    hourly = data.get("hourly", {})
    times = hourly.get("time", [])

    for i, time_str in enumerate(times):
        try:
            time = datetime.fromisoformat(time_str.replace("Z", "+00:00"))
            if time.tzinfo:
                time = time.replace(tzinfo=None)
        except ValueError:
            time = datetime.strptime(time_str, "%Y-%m-%dT%H:%M")

        hour = HourlyForecast(
            time=time,
            temp_2m=get_value(hourly, "temperature_2m", i),
            apparent_temp=get_value(hourly, "apparent_temperature", i),
            precipitation=get_value(hourly, "precipitation", i),
            rain=get_value(hourly, "rain", i),
            snowfall=get_value(hourly, "snowfall", i),
            snow_depth=get_value(hourly, "snow_depth", i),
            weather_code=get_value(hourly, "weather_code", i),
            cloud_cover=get_value(hourly, "cloud_cover", i),
            wind_speed=get_value(hourly, "wind_speed_10m", i),
            wind_gusts=get_value(hourly, "wind_gusts_10m", i),
            humidity=get_value(hourly, "relative_humidity_2m", i),
            dew_point=get_value(hourly, "dew_point_2m", i),
            freezing_level=get_value(hourly, "freezing_level_height", i),
        )
        forecast.hours.append(hour)

    return forecast


def get_value(hourly: dict, key: str, index: int):
    """Safely get value from hourly data."""
    arr = hourly.get(key, [])
    if index < len(arr):
        return arr[index]
    return None


def fetch_ukmo_forecast() -> ModelForecast:
    """Fetch UK Met Office (UKV 2km) forecast from Open-Meteo."""
    try:
        url = build_openmeteo_url(OPENMETEO_UKMO)
        data = fetch_json(url)
        forecast = parse_openmeteo_response(data, "UK Met Office (UKV 2km)", "ukmo")
        return forecast
    except Exception as e:
        return ModelForecast(
            model_name="UK Met Office (UKV 2km)",
            model_id="ukmo",
            error=str(e)
        )


def fetch_ecmwf_forecast() -> ModelForecast:
    """Fetch ECMWF forecast from Open-Meteo."""
    try:
        url = build_openmeteo_url(OPENMETEO_ECMWF)
        data = fetch_json(url)
        forecast = parse_openmeteo_response(data, "ECMWF IFS", "ecmwf")
        return forecast
    except Exception as e:
        return ModelForecast(
            model_name="ECMWF IFS",
            model_id="ecmwf",
            error=str(e)
        )


def fetch_gfs_forecast() -> ModelForecast:
    """Fetch GFS forecast from Open-Meteo."""
    try:
        url = build_openmeteo_url(OPENMETEO_GFS)
        data = fetch_json(url)
        forecast = parse_openmeteo_response(data, "GFS (NOAA)", "gfs")
        return forecast
    except Exception as e:
        return ModelForecast(
            model_name="GFS (NOAA)",
            model_id="gfs",
            error=str(e)
        )


def fetch_all_models(demo_mode: bool = False) -> list:
    """Fetch forecasts from all models."""
    if demo_mode:
        return generate_demo_forecasts()
    return [
        fetch_ukmo_forecast(),
        fetch_ecmwf_forecast(),
        fetch_gfs_forecast(),
    ]


def generate_demo_forecasts() -> list:
    """Generate demo forecast data for testing/demo purposes."""
    now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)

    # Scenario: Cold front moving through with snow overnight
    def make_forecast(model_name: str, model_id: str, snow_intensity: float, temp_offset: float) -> ModelForecast:
        forecast = ModelForecast(model_name=model_name, model_id=model_id)

        for i in range(72):  # 72 hours
            hour_time = now + timedelta(hours=i)
            hour_of_day = hour_time.hour

            # Temperature: drops overnight, coldest 03:00-06:00
            base_temp = 2.0 + temp_offset
            if 22 <= hour_of_day or hour_of_day < 6:
                temp = base_temp - 3.0 + random.uniform(-0.5, 0.5)
            elif 10 <= hour_of_day <= 15:
                temp = base_temp + 2.0 + random.uniform(-0.5, 0.5)
            else:
                temp = base_temp + random.uniform(-1, 1)

            # Snow: most likely 00:00-08:00 on night 1-2
            snowfall = 0.0
            weather_code = 3  # Overcast default

            if 6 <= i <= 18:  # First night into morning
                if random.random() < 0.7 * snow_intensity:
                    snowfall = random.uniform(0.1, 0.8) * snow_intensity
                    weather_code = random.choice([71, 73, 85])  # Snow codes
                elif random.random() < 0.3:
                    weather_code = 61  # Rain
            elif 24 <= i <= 36:  # Second night
                if random.random() < 0.4 * snow_intensity:
                    snowfall = random.uniform(0.05, 0.3) * snow_intensity
                    weather_code = 71  # Light snow

            # Frost risk when temp < 1
            if temp < 1 and weather_code not in SNOW_CODES:
                if random.random() < 0.3:
                    weather_code = 45  # Fog

            hour = HourlyForecast(
                time=hour_time,
                temp_2m=round(temp, 1),
                apparent_temp=round(temp - 2, 1),
                precipitation=round(snowfall * 0.8 + random.uniform(0, 0.2), 1) if snowfall > 0 else 0,
                rain=0.0 if weather_code in SNOW_CODES else round(random.uniform(0, 0.5), 1),
                snowfall=round(snowfall, 2),
                snow_depth=None,
                weather_code=weather_code,
                cloud_cover=random.randint(60, 100),
                wind_speed=round(random.uniform(5, 20), 1),
                wind_gusts=round(random.uniform(15, 35), 1),
                humidity=random.randint(70, 95),
                dew_point=round(temp - 3, 1),
                freezing_level=round(random.uniform(200, 800), 0) if temp < 3 else round(random.uniform(800, 1500), 0),
            )
            forecast.hours.append(hour)

        return forecast

    # Generate three models with slight variations
    # UKV: highest resolution, sees most local snow
    ukmo = make_forecast("UK Met Office (UKV 2km)", "ukmo", snow_intensity=1.2, temp_offset=-0.5)
    # ECMWF: moderate snow signal
    ecmwf = make_forecast("ECMWF IFS", "ecmwf", snow_intensity=0.9, temp_offset=0.0)
    # GFS: slightly warmer, less snow
    gfs = make_forecast("GFS (NOAA)", "gfs", snow_intensity=0.6, temp_offset=0.5)

    return [ukmo, ecmwf, gfs]


def analyze_agreement(forecasts: list, hours_ahead: int = 48) -> dict:
    """Analyze model agreement on snow/ice."""
    valid_forecasts = [f for f in forecasts if not f.error]

    if not valid_forecasts:
        return {"error": "No valid forecasts"}

    snow_counts = []
    ice_counts = []
    total_snow = []
    min_temps = []

    for f in valid_forecasts:
        snow_counts.append(len(f.snow_hours(hours_ahead)))
        ice_counts.append(len(f.ice_hours(hours_ahead)))
        total_snow.append(f.total_snowfall(hours_ahead))
        mt = f.min_temp(hours_ahead)
        if mt is not None:
            min_temps.append(mt)

    # Calculate agreement
    snow_agreement = "HIGH" if all(s > 0 for s in snow_counts) or all(s == 0 for s in snow_counts) else "LOW"
    ice_agreement = "HIGH" if all(i > 0 for i in ice_counts) or all(i == 0 for i in ice_counts) else "LOW"

    return {
        "models_valid": len(valid_forecasts),
        "snow_hours_by_model": dict(zip([f.model_id for f in valid_forecasts], snow_counts)),
        "ice_hours_by_model": dict(zip([f.model_id for f in valid_forecasts], ice_counts)),
        "total_snow_by_model": dict(zip([f.model_id for f in valid_forecasts], total_snow)),
        "min_temp_by_model": dict(zip([f.model_id for f in valid_forecasts], min_temps)),
        "snow_agreement": snow_agreement,
        "ice_agreement": ice_agreement,
        "any_snow": any(s > 0 for s in snow_counts),
        "any_ice": any(i > 0 for i in ice_counts),
        "all_snow": all(s > 0 for s in snow_counts) if snow_counts else False,
        "all_ice": all(i > 0 for i in ice_counts) if ice_counts else False,
    }


def generate_summary(forecasts: list, hours_ahead: int = 48) -> str:
    """Generate human-readable summary."""
    analysis = analyze_agreement(forecasts, hours_ahead)

    if "error" in analysis:
        return f"⚠️ {analysis['error']}"

    lines = []

    # Snow summary
    if analysis["all_snow"]:
        total_snow = analysis["total_snow_by_model"]
        avg_snow = sum(total_snow.values()) / len(total_snow)
        snow_range = f"{min(total_snow.values()):.1f}-{max(total_snow.values()):.1f}"
        lines.append(f"❄️ SNOW LIKELY - All models agree. Expected: {snow_range}cm (avg {avg_snow:.1f}cm)")
    elif analysis["any_snow"]:
        snow_models = [k for k, v in analysis["snow_hours_by_model"].items() if v > 0]
        lines.append(f"⚠️ SNOW POSSIBLE - {', '.join(snow_models).upper()} showing snow, others dry")
    else:
        lines.append("✓ No snow expected in next 48 hours")

    # Ice summary
    if analysis["all_ice"]:
        min_temps = analysis["min_temp_by_model"]
        coldest = min(min_temps.values()) if min_temps else None
        if coldest is not None:
            lines.append(f"🧊 FROST/ICE RISK - All models agree. Minimum temp: {coldest:.1f}°C")
        else:
            lines.append("🧊 FROST/ICE RISK - All models show freezing conditions")
    elif analysis["any_ice"]:
        ice_models = [k for k, v in analysis["ice_hours_by_model"].items() if v > 0]
        lines.append(f"⚠️ Possible frost/ice - {', '.join(ice_models).upper()} showing risk")
    else:
        lines.append("✓ No significant frost/ice risk")

    return "\n".join(lines)


def format_hour(h: HourlyForecast) -> str:
    """Format a single hour for display."""
    snow_indicator = "❄️" if h.is_snow_likely else "  "
    ice_indicator = "🧊" if h.is_ice_risk else "  "

    temp = f"{h.temp_2m:5.1f}°C" if h.temp_2m is not None else "  N/A "
    precip = f"{h.precipitation:4.1f}mm" if h.precipitation is not None else " N/A "
    snow = f"{h.snowfall:4.1f}cm" if h.snowfall is not None else " N/A "

    return f"{h.time.strftime('%a %H:%M')} {snow_indicator}{ice_indicator} {temp} | Precip: {precip} | Snow: {snow} | {h.weather_description}"


def print_model_forecast(forecast: ModelForecast, hours_ahead: int = 48):
    """Print forecast for a single model."""
    print(f"\n{'='*70}")
    print(f"📡 {forecast.model_name}")
    print(f"{'='*70}")

    if forecast.error:
        print(f"❌ Error: {forecast.error}")
        return

    hours = forecast.get_hours_ahead(0, hours_ahead)
    if not hours:
        print("No forecast data available")
        return

    # Summary stats
    snow_total = forecast.total_snowfall(hours_ahead)
    min_temp = forecast.min_temp(hours_ahead)
    snow_hrs = len(forecast.snow_hours(hours_ahead))
    ice_hrs = len(forecast.ice_hours(hours_ahead))

    print(f"📊 Next {hours_ahead}h: Snow total: {snow_total:.1f}cm | Min temp: {min_temp:.1f}°C | Snow hours: {snow_hrs} | Ice hours: {ice_hrs}")
    print("-" * 70)

    # Show key hours (every 3 hours)
    print("\n🕐 Forecast timeline (3-hourly):")
    for i, h in enumerate(hours):
        if i % 3 == 0:  # Every 3 hours
            print(format_hour(h))


def print_comparison_table(forecasts: list, hours_ahead: int = 48):
    """Print side-by-side model comparison."""
    print(f"\n{'='*70}")
    print("📊 MODEL COMPARISON")
    print(f"{'='*70}")

    valid = [f for f in forecasts if not f.error]
    if not valid:
        print("No valid forecasts to compare")
        return

    # Header
    header = f"{'Metric':<25}"
    for f in valid:
        header += f" | {f.model_id.upper():>10}"
    print(header)
    print("-" * len(header))

    # Metrics
    metrics = [
        ("Total snowfall (cm)", lambda f: f"{f.total_snowfall(hours_ahead):.1f}"),
        ("Min temperature (°C)", lambda f: f"{f.min_temp(hours_ahead):.1f}" if f.min_temp(hours_ahead) else "N/A"),
        ("Hours with snow", lambda f: str(len(f.snow_hours(hours_ahead)))),
        ("Hours with ice/frost", lambda f: str(len(f.ice_hours(hours_ahead)))),
    ]

    for name, getter in metrics:
        row = f"{name:<25}"
        for f in valid:
            row += f" | {getter(f):>10}"
        print(row)


def get_tropical_tidbits_urls() -> dict:
    """Get Tropical Tidbits chart URLs for snow/precip."""
    # Get current model run time (round down to nearest 6 hours)
    now = datetime.utcnow()
    run_hour = (now.hour // 6) * 6
    run_time = now.replace(hour=run_hour, minute=0, second=0, microsecond=0)

    # If too close to run time, use previous run
    if (now - run_time).total_seconds() < 3600 * 3:
        run_time -= timedelta(hours=6)

    run_str = run_time.strftime("%Y%m%d%H")

    # Model chart URLs - these show UK/Europe region
    charts = {
        "GFS Snow Depth": f"{TROPICAL_TIDBITS_BASE}/gfs/{run_str}/gfs_asnow_uk_1.png",
        "GFS Precip Type": f"{TROPICAL_TIDBITS_BASE}/gfs/{run_str}/gfs_ref_frzn_uk_1.png",
        "GFS 2m Temp": f"{TROPICAL_TIDBITS_BASE}/gfs/{run_str}/gfs_T2m_uk_1.png",
        "ECMWF Snow Depth": f"{TROPICAL_TIDBITS_BASE}/ecmwf/{run_str}/ecmwf_asnow_uk_1.png",
        "ECMWF Precip": f"{TROPICAL_TIDBITS_BASE}/ecmwf/{run_str}/ecmwf_mslp_pcpn_uk_1.png",
    }

    return {
        "run_time": run_time.strftime("%Y-%m-%d %HZ"),
        "charts": charts,
    }


def download_chart(url: str, output_path: str) -> bool:
    """Download a chart image from Tropical Tidbits."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.tropicaltidbits.com/analysis/models/",
    }
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            with open(output_path, 'wb') as f:
                f.write(response.read())
        return True
    except Exception:
        return False


def print_dashboard(demo_mode: bool = False):
    """Main dashboard display."""
    print("\n" + "=" * 70)
    print("🌨️  UK WEATHER DASHBOARD - Snow/Ice Risk for Travel Planning")
    print("=" * 70)
    print(f"📍 Location: {LOCATION_NAME} ({LATITUDE}°N, {LONGITUDE}°E)")
    print(f"🕐 Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M')} UTC")
    if demo_mode:
        print("⚠️  DEMO MODE - Using simulated data (no API calls)")
    print("=" * 70)

    # Fetch all models
    if demo_mode:
        print("\n⏳ Generating demo forecast data...")
    else:
        print("\n⏳ Fetching model data from Open-Meteo API...")
    forecasts = fetch_all_models(demo_mode=demo_mode)

    # Print summary first (most important)
    print("\n" + "=" * 70)
    print("📋 EXECUTIVE SUMMARY (Next 48 hours)")
    print("=" * 70)
    print(generate_summary(forecasts, 48))

    # Comparison table
    print_comparison_table(forecasts, 48)

    # Detailed forecasts
    for f in forecasts:
        print_model_forecast(f, 48)

    # Chart URLs
    chart_info = get_tropical_tidbits_urls()
    print(f"\n{'='*70}")
    print(f"🗺️ VISUAL CHARTS (Run: {chart_info['run_time']})")
    print(f"{'='*70}")
    print("Open these URLs in browser for visual model charts:")
    for name, url in chart_info["charts"].items():
        print(f"  • {name}: {url}")

    print("\n" + "=" * 70)
    print("📱 Tip: Run with --download-charts to save chart images locally")
    print("=" * 70)


def download_all_charts(output_dir: str = "weather_charts"):
    """Download all chart images to local directory."""
    chart_info = get_tropical_tidbits_urls()

    os.makedirs(output_dir, exist_ok=True)

    print(f"\n📥 Downloading charts to {output_dir}/...")
    for name, url in chart_info["charts"].items():
        filename = name.lower().replace(" ", "_") + ".png"
        filepath = os.path.join(output_dir, filename)
        print(f"  • {name}...", end=" ")
        if download_chart(url, filepath):
            print("✓")
        else:
            print("✗ (failed)")


def main():
    """Main entry point."""
    global LATITUDE, LONGITUDE, LOCATION_NAME
    import argparse

    parser = argparse.ArgumentParser(
        description="UK Weather Dashboard for Snow/Ice Risk Planning",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                      Show dashboard (live API data)
  %(prog)s --demo               Demo mode with sample snow data
  %(prog)s --download-charts    Also download chart images
  %(prog)s --json               Output as JSON
  %(prog)s --summary            Show only executive summary
  %(prog)s --lat 51.5 --lon -0.1 --location "London"  Custom location

Environment variables:
  WEATHER_LAT       Override latitude
  WEATHER_LON       Override longitude
  WEATHER_LOCATION  Override location name
        """
    )
    parser.add_argument("--demo", action="store_true",
                        help="Demo mode with simulated snow scenario (no API calls)")
    parser.add_argument("--download-charts", action="store_true",
                        help="Download Tropical Tidbits chart images")
    parser.add_argument("--json", action="store_true",
                        help="Output data as JSON")
    parser.add_argument("--summary", action="store_true",
                        help="Show only the executive summary")
    parser.add_argument("--hours", type=int, default=48,
                        help="Forecast hours ahead (default: 48)")
    parser.add_argument("--lat", type=float, default=None,
                        help="Latitude (default: 51.38 for Gillingham)")
    parser.add_argument("--lon", type=float, default=None,
                        help="Longitude (default: 0.55)")
    parser.add_argument("--location", type=str, default=None,
                        help="Location name for display")

    args = parser.parse_args()

    # Override location if specified
    if args.lat is not None:
        LATITUDE = args.lat
    if args.lon is not None:
        LONGITUDE = args.lon
    if args.location is not None:
        LOCATION_NAME = args.location

    demo_mode = args.demo

    if args.json:
        # JSON output mode
        forecasts = fetch_all_models(demo_mode=demo_mode)
        output = {
            "location": {"name": LOCATION_NAME, "lat": LATITUDE, "lon": LONGITUDE},
            "generated_utc": datetime.utcnow().isoformat(),
            "hours_ahead": args.hours,
            "demo_mode": demo_mode,
            "analysis": analyze_agreement(forecasts, args.hours),
            "models": {},
        }
        for f in forecasts:
            model_data = {
                "name": f.model_name,
                "error": f.error,
            }
            if not f.error:
                model_data.update({
                    "total_snowfall_cm": f.total_snowfall(args.hours),
                    "min_temp_c": f.min_temp(args.hours),
                    "snow_hours": len(f.snow_hours(args.hours)),
                    "ice_hours": len(f.ice_hours(args.hours)),
                })
            output["models"][f.model_id] = model_data

        print(json.dumps(output, indent=2))
    elif args.summary:
        # Summary only mode
        mode_str = " [DEMO]" if demo_mode else ""
        print(f"📍 {LOCATION_NAME}{mode_str} - {datetime.utcnow().strftime('%Y-%m-%d %H:%M')} UTC")
        print("-" * 50)
        forecasts = fetch_all_models(demo_mode=demo_mode)
        print(generate_summary(forecasts, args.hours))
    else:
        # Full dashboard
        print_dashboard(demo_mode=demo_mode)

        if args.download_charts:
            download_all_charts()


if __name__ == "__main__":
    main()
