from locust import LoadTestShape

from locustfile import ImageProcessingUser


class ContinuousRampShape(LoadTestShape):
    # (seconds since the start, users): linear in between.
    points = [(0, 5), (60, 5), (240, 80), (420, 80), (600, 5)]

    def tick(self):
        run_time = self.get_run_time()

        for (t0, u0), (t1, u1) in zip(self.points, self.points[1:]):
            if run_time < t1:
                users = u0 + (u1 - u0) * (run_time - t0) / (t1 - t0)
                return round(users), 5, [ImageProcessingUser]

        return None
