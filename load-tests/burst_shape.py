from locust import LoadTestShape

from locustfile import ImageProcessingUser


class BurstyShape(LoadTestShape):
    # "duration" is the end of the stage, in seconds since the start.
    stages = [
        {"duration": 60, "users": 10, "spawn_rate": 10},
        {"duration": 120, "users": 80, "spawn_rate": 80},
        {"duration": 240, "users": 10, "spawn_rate": 80},
        {"duration": 300, "users": 80, "spawn_rate": 80},
        {"duration": 420, "users": 10, "spawn_rate": 80},
    ]

    def tick(self):
        run_time = self.get_run_time()

        for stage in self.stages:
            if run_time < stage["duration"]:
                return stage["users"], stage["spawn_rate"], [ImageProcessingUser]

        return None
