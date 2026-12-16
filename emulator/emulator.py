import asyncio
import logging
import os
import random
import time
from datetime import datetime, timezone
import aiohttp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("iot-emulator")

TARGET_URL = os.getenv("TARGET_URL", "http://localhost:7071/api/ingest")
API_KEY = os.getenv("API_KEY", "dev-secret-key")
RUN_DURATION_SEC = int(os.getenv("RUN_DURATION_SEC", "15"))

SENSORS = [
    {
        "sensor_id": "sensor-temp-01",
        "sensor_type": "temperature",
        "unit": "C",
        "location": {"lat": 49.8397, "lon": 24.0297},
        "base": 21.5,
        "spread": 4.0,
        "anomaly_val": 58.0,
    },
    {
        "sensor_id": "sensor-hum-01",
        "sensor_type": "humidity",
        "unit": "%",
        "location": {"lat": 49.8401, "lon": 24.0305},
        "base": 62.0,
        "spread": 12.0,
        "anomaly_val": 96.5,
    },
    {
        "sensor_id": "sensor-wind-01",
        "sensor_type": "wind_speed",
        "unit": "m/s",
        "location": {"lat": 49.8390, "lon": 24.0285},
        "base": 6.5,
        "spread": 3.5,
        "anomaly_val": 29.4,
    },
]


def generate_reading(sensor: dict) -> dict:
    # Inject an occasional out-of-range spike (~8% chance) to test anomaly detection
    if random.random() < 0.08:
        value = round(sensor["anomaly_val"] + random.uniform(-1.5, 2.5), 2)
    else:
        value = round(sensor["base"] + random.uniform(-sensor["spread"], sensor["spread"]), 2)
        if sensor["sensor_type"] in ("humidity", "wind_speed"):
            value = max(0.0, value)

    return {
        "sensor_id": sensor["sensor_id"],
        "sensor_type": sensor["sensor_type"],
        "value": value,
        "unit": sensor["unit"],
        "location": sensor["location"],
        "measured_at": datetime.now(timezone.utc).isoformat(),
    }


async def sensor_loop(
    session: aiohttp.ClientSession,
    sensor: dict,
    stop_event: asyncio.Event,
    stats: dict,
):
    headers = {"Content-Type": "application/json", "x-api-key": API_KEY}

    while not stop_event.is_set():
        payload = generate_reading(sensor)
        try:
            async with session.post(TARGET_URL, json=payload, headers=headers, timeout=10) as resp:
                if resp.status == 202:
                    stats["ok"] += 1
                else:
                    stats["err"] += 1
                    body = await resp.text()
                    logger.warning("[%s] HTTP %s: %s", sensor["sensor_id"], resp.status, body[:120])
        except Exception as exc:
            stats["err"] += 1
            logger.error("[%s] Request failed: %s", sensor["sensor_id"], exc)

        # Jittered interval between readings (0.25s - 0.6s)
        await asyncio.sleep(random.uniform(0.25, 0.6))


async def main():
    logger.info("Starting emulator for %ss -> %s", RUN_DURATION_SEC, TARGET_URL)
    stop_event = asyncio.Event()
    stats = {"ok": 0, "err": 0}
    start_time = time.monotonic()

    async with aiohttp.ClientSession() as session:
        tasks = [
            asyncio.create_task(sensor_loop(session, sensor, stop_event, stats))
            for sensor in SENSORS
        ]

        while time.monotonic() - start_time < RUN_DURATION_SEC:
            await asyncio.sleep(1.0)
            logger.info("Progress -> sent: %d | failed: %d", stats["ok"], stats["err"])

        stop_event.set()
        await asyncio.gather(*tasks, return_exceptions=True)

    logger.info("Done. Total sent: %d, failed: %d", stats["ok"], stats["err"])


if __name__ == "__main__":
    asyncio.run(main())
