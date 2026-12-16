# IoT Serverless Telemetry Pipeline (Microsoft Azure)

Лабораторна робота №3: безсерверний (Serverless) конвеєр збору, асинхронної обробки та збереження телеметрії з IoT-датчиків на базі **Microsoft Azure**, розгорнутий за принципом Infrastructure-as-Code (**Terraform**).

## Структура проєкту

~~~text
iot-serverless-azure/
├── emulator/               # Docker-емулятор 3 IoT-датчиків (asyncio + aiohttp)
│   ├── Dockerfile
│   ├── requirements.txt
│   └── emulator.py
├── functions/              # Azure Functions (Python 3.11, Flex Consumption FC1)
│   ├── host.json
│   ├── requirements.txt
│   └── function_app.py     # HTTP Ingest, Service Bus Trigger, HTTP History API
├── terraform/              # Опис інфраструктури Azure (IaC)
│   ├── main.tf
│   ├── variables.tf
│   └── outputs.tf
├── docs/                   # Технічна документація та обґрунтування рішень
│   ├── ARCHITECTURE.md
│   ├── INGEST.md
│   ├── PROCESSING.md
│   └── DATA.md
└── README.md
~~~

## Швидкий старт

### 1. Розгортання інфраструктури в Azure
~~~bash
cd terraform
export TF_VAR_ingest_api_key="super-secret-iot-key-2026"
terraform init
terraform apply -auto-approve
~~~

### 2. Збірка та запуск Docker-емулятора датчиків
~~~bash
cd ../emulator
docker build -t iot-emulator .

INGEST_URL=$(cd ../terraform && terraform output -raw ingest_url)
docker run --rm \
  -e TARGET_URL="$INGEST_URL" \
  -e API_KEY="super-secret-iot-key-2026" \
  -e RUN_DURATION_SEC=15 \
  iot-emulator
~~~

### 3. Читання історії вимірювань
~~~bash
BASE_URL="https://$(cd ../terraform && terraform output -raw function_app_name).azurewebsites.net/api"

curl -s "$BASE_URL/sensors/sensor-wind-01/history?limit=5" | python3 -m json.tool
curl -s "$BASE_URL/sensors/sensor-temp-01/history?from=2026-12-16T00:00:00Z&limit=10" | python3 -m json.tool
~~~

### 4. Видалення хмарних ресурсів після тестування
~~~bash
cd ../terraform
terraform destroy -auto-approve
~~~
