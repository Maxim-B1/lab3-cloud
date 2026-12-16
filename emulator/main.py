import asyncio
import logging
import os
import random
import signal
from datetime import datetime, timezone
import aiohttp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("emulator")

TARGET_URL = os.getenv("TARGET_URL", "http://localhost:7071/api/ingest")
API_KEY = os.getenv("API_KEY", "dev-secret-key")
RUN_DURATION_SEC = int(os.getenv("RUN_DURATION_SEC", "300"))


SENSORS = [
    {
        "sensor_id": "sensor-temp-01",
        "sensor_type": "temperature",
        "interval_ms": max(20, min(100, int(os.getenv("TEMP_INTERVAL_MS", "50")))),
        "min_val": 18.0,
        "max_val": 32.0,
        "unit": "C",
        "location": {"lat": 49.8397, "lon": 24.0297},
    },
    {
        "sensor_id": "sensor-hum-01",
        "sensor_type": "humidity",
        "interval_ms": max(20, min(100, int(os.getenv("HUM_INTERVAL_MS", "70")))),
        "min_val": 30.0,
        "max_val": 85.0,
        "unit": "%",
        "location": {"lat": 49.8401, "lon": 24.0305},
    },
    {
        "sensor_id": "sensor-wind-01",
        "sensor_type": "wind_speed",
        "interval_ms": max(20, min(100, int(os.getenv("WIND_INTERVAL_MS", "90")))),
        "min_val": 0.5,
        "max_val": 18.0,
        "unit": "m/s",
        "location": {"lat": 49.8390, "lon": 24.0285},
    },
]


stats = {"sent": 0, "errors": 0}
stop_event = asyncio.Event()


def generate_payload(sensor: dict) -> dict:
    if random.random() < 0.05:
        value = round(sensor["max_val"] * 1.8, 2)
    else:
        value = round(random.uniform(sensor["min_val"], sensor["max_val"]), 2)

    return {
        "sensor_id": sensor["sensor_id"],
        "sensor_type": sensor["sensor_type"],
        "value": value,
        "unit": sensor["unit"],
        "location": sensor["location"],
        "measured_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


async def sensor_worker(session: aiohttp.ClientSession, sensor: dict):
    interval_sec = sensor["interval_ms"] / 1000.0
    headers = {
        "Content-Type": "application/json",
        "x-api-key": API_KEY,
    }

    while not stop_event.is_set():
        start_time = asyncio.get_running_loop().time()
        payload = generate_payload(sensor)

        try:
            async with session.post(TARGET_URL, json=payload, headers=headers) as resp:
                if resp.status in (200, 202):
                    stats["sent"] += 1
                else:
                    stats["errors"] += 1
                    text = await resp.text()
                    logger.warning(f"[{sensor['sensor_id']}] HTTP {resp.status}: {text[:100]}")
        except Exception as e:
            stats["errors"] += 1
            logger.error(f"[{sensor['sensor_id']}] Помилка з'єднання: {e}")

        elapsed = asyncio.get_running_loop().time() - start_time
        await asyncio.sleep(max(0.0, interval_sec - elapsed))


async def stats_reporter():
    while not stop_event.is_set():
        await asyncio.sleep(5)
        logger.info(f"Статистика -> Успішно надіслано: {stats['sent']} | Помилок: {stats['errors']}")


async def main():
    logger.info(f"Запуск емулятора на {RUN_DURATION_SEC} сек. Ціль: {TARGET_URL}")
    connector = aiohttp.TCPConnector(limit=50)
    timeout = aiohttp.ClientTimeout(total=5)

    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        tasks = [asyncio.create_task(sensor_worker(session, s)) for s in SENSORS]
        reporter_task = asyncio.create_task(stats_reporter())

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=RUN_DURATION_SEC)
        except asyncio.TimeoutError:
            logger.info("Час демонстрації вичерпано. Зупинка...")
            stop_event.set()

        await asyncio.gather(*tasks, return_exceptions=True)
        reporter_task.cancel()

    logger.info(f"Завершено. Всього надіслано: {stats['sent']}, помилок: {stats['errors']}")


if __name__ == "__main__":
    loop = asyncio.new_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    loop.run_until_complete(main())
