from locust import LoadTestShape

from locustfile import ImageProcessingUser


class ColdStartShape(LoadTestShape):
    # Leave the function idle before the run, so the first burst hits cold environments.
    stages = [
        {"duration": 30, "users": 0, "spawn_rate": 1},
        {"duration": 90, "users": 100, "spawn_rate": 100},
        {"duration": 210, "users": 0, "spawn_rate": 100},
        {"duration": 270, "users": 100, "spawn_rate": 100},
        {"duration": 300, "users": 0, "spawn_rate": 100},
    ]

    def tick(self):
        run_time = self.get_run_time()

        for stage in self.stages:
            if run_time < stage["duration"]:
                return stage["users"], stage["spawn_rate"], [ImageProcessingUser]

        return None
