import csv
import json
import os
import time
from datetime import datetime
from pathlib import Path

from gevent.lock import Semaphore
from locust import HttpUser, between, events, task


IMAGE_CLASSES = ("small", "medium", "large")
DEFAULT_API_PATH = "/default/process"
DEFAULT_WAIT_SECONDS = 0.0
CSV_FIELDS = (
    "experiment",
    "run_label",
    "test_id",
    "image_class",
    "image_number",
    "key",
    "memory_mb",
    "status_code",
    "ok",
    "error",
    "client_latency_seconds",
    "fetch_seconds",
    "processing_seconds",
    "upload_seconds",
    "lambda_total_seconds",
    "cold_start",
    "request_id",
    "output_key",
)


def env_int(name, default):
    value = os.getenv(name)
    if value is None or value == "":
        return default

    return int(value)


def env_float(name, default):
    value = os.getenv(name)
    if value is None or value == "":
        return default

    return float(value)


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None or value == "":
        return default

    return value.lower() in {"1", "true", "yes", "on"}


def validate_positive(value, name):
    if value < 1:
        raise ValueError(f"{name} must be greater than 0")


class ExperimentPlan:
    def __init__(self):
        self.experiment = os.getenv("EXPERIMENT", "3")
        self.count = env_int("COUNT", self.default_count())
        self.repetitions = env_int("REPETITIONS", 3)
        self.memory_mb = os.getenv("MEMORY_MB", "")
        self.test_id_prefix = os.getenv(
            "TEST_ID_PREFIX",
            f"locust-{datetime.now().strftime('%Y%m%d_%H%M%S')}",
        )
        self.api_path = os.getenv("API_PATH", DEFAULT_API_PATH)
        self.output_dir = Path(os.getenv("OUTPUT_DIR", "results"))
        self.cycle_tasks = env_bool("CYCLE_TASKS", False)
        self.output_path = self.output_dir / (
            f"locust_experiment_{self.experiment}_"
            f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        )
        self.lock = Semaphore()
        self.next_index = 0
        self.completed = 0
        self.tasks = self.build_tasks()

        self.output_dir.mkdir(parents=True, exist_ok=True)
        with self.output_path.open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
            writer.writeheader()

    def default_count(self):
        if os.getenv("EXPERIMENT", "3") == "2":
            return 15
        if os.getenv("EXPERIMENT", "3") == "3":
            return 50
        return 20

    def build_tasks(self):
        validate_positive(self.count, "COUNT")
        validate_positive(self.repetitions, "REPETITIONS")

        if self.experiment == "1":
            return self.build_experiment_1()

        if self.experiment == "2":
            return self.build_experiment_2()

        if self.experiment == "3":
            return self.build_experiment_3()

        if self.experiment == "4":
            return self.build_experiment_4()

        if self.experiment == "5":
            return self.build_experiment_5()

        raise ValueError("EXPERIMENT must be one of: 1, 2, 3, 4, 5")

    def build_experiment_1(self):
        tasks = []
        for repetition in range(1, self.repetitions + 1):
            for image_class in IMAGE_CLASSES:
                test_id = f"{self.test_id_prefix}-exp1-{image_class}-rep{repetition}"
                for image_number in range(1, self.count + 1):
                    tasks.append(
                        self.make_task(
                            experiment="1",
                            run_label=f"{image_class}-rep{repetition}",
                            image_class=image_class,
                            image_number=image_number,
                            test_id=test_id,
                        )
                    )

        return tasks

    def build_experiment_2(self):
        tasks = []
        memory_label = self.memory_mb or "unknown"
        for repetition in range(1, self.repetitions + 1):
            test_id = (
                f"{self.test_id_prefix}-exp2-large-"
                f"{memory_label}mb-rep{repetition}"
            )
            for image_number in range(1, self.count + 1):
                tasks.append(
                    self.make_task(
                        experiment="2",
                        run_label=f"large-{memory_label}mb-rep{repetition}",
                        image_class="large",
                        image_number=image_number,
                        test_id=test_id,
                    )
                )

        return tasks

    def build_experiment_3(self):
        test_id = f"{self.test_id_prefix}-exp3-medium"
        return [
            self.make_task(
                experiment="3",
                run_label="medium-scalability",
                image_class="medium",
                image_number=image_number,
                test_id=test_id,
            )
            for image_number in range(1, self.count + 1)
        ]

    def build_experiment_4(self):
        test_id = f"{self.test_id_prefix}-exp4-burst-medium"
        return [
            self.make_task(
                experiment="4",
                run_label="medium-bursty",
                image_class="medium",
                image_number=image_number,
                test_id=test_id,
            )
            for image_number in range(1, self.count + 1)
        ]

    def build_experiment_5(self):
        test_id = f"{self.test_id_prefix}-exp5-cold-start-large"
        return [
            self.make_task(
                experiment="5",
                run_label="large-cold-start",
                image_class="large",
                image_number=image_number,
                test_id=test_id,
            )
            for image_number in range(1, self.count + 1)
        ]

    def make_task(self, experiment, run_label, image_class, image_number, test_id):
        return {
            "experiment": experiment,
            "run_label": run_label,
            "test_id": test_id,
            "image_class": image_class,
            "image_number": image_number,
            "key": f"{image_class}_{image_number}.jpg",
            "memory_mb": self.memory_mb,
        }

    def next_task(self):
        with self.lock:
            if self.next_index >= len(self.tasks):
                if self.cycle_tasks:
                    self.next_index = 0
                else:
                    return None

            if not self.tasks:
                return None

            task_item = self.tasks[self.next_index]
            self.next_index += 1
            return task_item

    def record_result(self, task_item, status_code, client_latency_seconds, body):
        parsed_body = {}
        parse_error = ""

        if body:
            try:
                parsed_body = json.loads(body)
            except json.JSONDecodeError as error:
                parse_error = str(error)

        row = {
            "experiment": task_item["experiment"],
            "run_label": task_item["run_label"],
            "test_id": task_item["test_id"],
            "image_class": task_item["image_class"],
            "image_number": task_item["image_number"],
            "key": task_item["key"],
            "memory_mb": task_item["memory_mb"],
            "status_code": status_code,
            "ok": parsed_body.get("ok", status_code == 200),
            "error": parsed_body.get("error", parse_error),
            "client_latency_seconds": round(client_latency_seconds, 6),
            "fetch_seconds": parsed_body.get("fetch_seconds", ""),
            "processing_seconds": parsed_body.get("processing_seconds", ""),
            "upload_seconds": parsed_body.get("upload_seconds", ""),
            "lambda_total_seconds": parsed_body.get("total_seconds", ""),
            "cold_start": parsed_body.get("cold_start", ""),
            "request_id": parsed_body.get("request_id", ""),
            "output_key": parsed_body.get("output_key", ""),
        }

        with self.lock:
            with self.output_path.open("a", newline="", encoding="utf-8") as csv_file:
                writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
                writer.writerow(row)

            self.completed += 1
            return not self.cycle_tasks and self.completed >= len(self.tasks)


PLAN = ExperimentPlan()


@events.test_start.add_listener
def on_test_start(environment, **_kwargs):
    print(f"Locust experiment {PLAN.experiment}")
    print(f"Planned requests: {len(PLAN.tasks)}")
    print(f"Cycle tasks: {PLAN.cycle_tasks}")
    print(f"Output CSV: {PLAN.output_path}")
    print(f"API path: {PLAN.api_path}")


class ImageProcessingUser(HttpUser):
    wait_time = between(
        env_float("WAIT_MIN_SECONDS", DEFAULT_WAIT_SECONDS),
        env_float("WAIT_MAX_SECONDS", DEFAULT_WAIT_SECONDS),
    )

    @task
    def process_image(self):
        task_item = PLAN.next_task()
        if task_item is None:
            self.environment.runner.quit()
            return

        payload = {
            "key": task_item["key"],
            "image_class": task_item["image_class"],
            "test_id": task_item["test_id"],
        }

        start_time = time.perf_counter()
        with self.client.post(
            PLAN.api_path,
            json=payload,
            name=f"exp{task_item['experiment']}/{task_item['image_class']}",
            catch_response=True,
        ) as response:
            client_latency_seconds = time.perf_counter() - start_time
            response_body = response.text
            status_code = response.status_code

            try:
                response_json = response.json()
            except ValueError:
                response.failure("Invalid JSON response")
            else:
                if response.status_code != 200 or not response_json.get("ok"):
                    response.failure(response_json.get("error", "Request failed"))
                else:
                    response.success()

            should_stop = PLAN.record_result(
                task_item,
                status_code,
                client_latency_seconds,
                response_body,
            )

        if should_stop:
            self.environment.runner.quit()
