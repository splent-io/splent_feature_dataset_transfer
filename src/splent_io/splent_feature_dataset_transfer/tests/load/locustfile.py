from locust import HttpUser, TaskSet, between, task
from splent_framework.environment.host import get_host_for_locust_testing


class SplentFeatureDatasetTransferBehavior(TaskSet):
    def on_start(self):
        self.index()

    @task
    def index(self):
        # The inbox is the account's: a visitor is sent to sign in (302).
        with self.client.get(
            "/transfers", allow_redirects=False, catch_response=True
        ) as response:
            if response.status_code in (200, 302):
                response.success()
            else:
                response.failure(
                    f"SplentFeatureDatasetTransfer inbox returned {response.status_code}"
                )


class SplentFeatureDatasetTransferUser(HttpUser):
    tasks = [SplentFeatureDatasetTransferBehavior]
    wait_time = between(5, 9)
    host = get_host_for_locust_testing()
